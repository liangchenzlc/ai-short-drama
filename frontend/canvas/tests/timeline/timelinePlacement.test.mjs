import assert from "node:assert/strict";
import test from "node:test";
import { moveTimelineClip } from "../../src/lib/timeline/timeline-placement.ts";

const first = { id: "intro", trackId: "video", startMs: 0, durationMs: 1000 };
const second = { id: "scene", trackId: "video", startMs: 1000, durationMs: 1000 };
const sound = { id: "sound", trackId: "audio", startMs: 0, durationMs: 2000 };
const clips = [first, second, sound];

test("首段拖动时同轨片段让位，跨过中点时换序，回拖不积累位移", () => {
    assert.deepEqual(moveTimelineClip(clips, first, 250).map(clip => clip.startMs), [250, 1250, 0]);
    assert.deepEqual(moveTimelineClip(clips, first, 1000).map(clip => clip.startMs), [1000, 0, 0]);
    assert.deepEqual(moveTimelineClip(clips, first, 0), clips);
    assert.equal(moveTimelineClip(clips, second, 900), null);
});
