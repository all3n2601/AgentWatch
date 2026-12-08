import { serverLiveApi } from "./experiments";
import { loadLiveComparePageWith } from "./live-compare-load-core";

/** The member's Compare page model, read through the signed-in session. */
export const loadLiveComparePage = (requested: {
  run?: string;
  baseline?: string;
}) => loadLiveComparePageWith(serverLiveApi(), requested);
