import { App } from "antd";
import { useEffect, useRef } from "react";

type Actions = { open: boolean; scope: string; dirty: () => boolean; close: () => void; confirm: () => void; busy?: boolean };

// rc-motion waits for animationend; reduced-motion CSS intentionally has no animation.
export function editorDialogMotion() {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? { transitionName: "", maskTransitionName: "" } : {};
}

export function useEditorActions(actions: Actions) {
    const { modal } = App.useApp();
    const asking = useRef(false);
    const requestClose = () => {
        if (actions.busy || asking.current) return;
        if (!actions.dirty()) return actions.close();
        asking.current = true;
        modal.confirm({ ...editorDialogMotion(), centered: true, title: "放弃未保存的修改？", content: "退出后，本次编辑不会保留。", okText: "放弃修改", cancelText: "继续编辑", okButtonProps: { danger: true }, onOk: actions.close, afterClose: () => { asking.current = false; } });
    };
    const latest = useRef({ actions, requestClose });
    latest.current = { actions, requestClose };
    useEffect(() => {
        if (!actions.open) return;
        const root = document.querySelector<HTMLElement>(actions.scope);
        if (root) root.dataset.canvasEditorKeys = "true";
        const inline = root && !root.closest(".ant-modal");
        if (inline && !root.contains(document.activeElement)) {
            root.tabIndex = -1;
            root.focus({ preventScroll: true });
        }
        const keydown = (event: KeyboardEvent) => {
            if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey || event.metaKey || event.ctrlKey || event.shiftKey || !["Enter", "Escape"].includes(event.key)) return;
            const target = event.target;
            if (!(target instanceof Element) || asking.current || latest.current.actions.busy) return;
            const current = root?.isConnected ? root : document.querySelector(actions.scope);
            if (!current || document.querySelector(".ant-modal-confirm")) return;
            const dialog = current.closest(".ant-modal-wrap");
            if (!current.contains(target) && target !== document.body && !dialog?.contains(target)) return;
            if (event.key === "Enter" && target.closest("button,a,input[type=range],textarea,[role=combobox],[contenteditable=true]")) return;
            event.preventDefault(); event.stopImmediatePropagation();
            if (event.key === "Escape") latest.current.requestClose(); else latest.current.actions.confirm();
        };
        window.addEventListener("keydown", keydown, true);
        return () => {
            if (root) delete root.dataset.canvasEditorKeys;
            window.removeEventListener("keydown", keydown, true);
        };
    }, [actions.open, actions.scope]);
    return requestClose;
}
