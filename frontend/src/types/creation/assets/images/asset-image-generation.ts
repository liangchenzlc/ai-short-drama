import type { AssetScope } from '@host/types/creation/assets/management';
import type { UserCreationDraft } from '@host/types/creation/drafts/requests';

export interface AssetImageOptions {
  scope: AssetScope;
  draft: UserCreationDraft;
}
