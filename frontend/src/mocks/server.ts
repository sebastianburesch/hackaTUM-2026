/** MSW for vitest (Node): `server.listen()` in tests that render pages against the recorded fixtures. */
import { setupServer } from "msw/node";

import { handlers } from "./handlers";

export const server = setupServer(...handlers);
