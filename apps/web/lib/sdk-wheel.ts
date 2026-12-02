import "server-only";
import { readSdkWheel, sdkWheelDirectory } from "./sdk-wheel-core";

/** The SDK wheel in the directory `AGENTWATCH_SDK_DIR` names, verified against its manifest. */
export function readConfiguredSdkWheel() {
  return readSdkWheel(sdkWheelDirectory(process.env, process.cwd()));
}
