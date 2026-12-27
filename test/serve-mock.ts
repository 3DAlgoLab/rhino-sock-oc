// Dev helper: run the mock Rhino server on a fixed port (default 9876)
// so a real OpenCode session can exercise the rhino tools without Rhino.
import { startMockServer } from "./mock-server.js";

const port = Number(process.env.RHINO_MOCK_PORT ?? 9876);
const mock = await startMockServer();
console.log(`mock rhino server listening on 127.0.0.1:${mock.port}`);
if (mock.port !== port) console.warn(`wanted port ${port}, got ${mock.port}`);
process.on("SIGINT", () => void mock.close().then(() => process.exit(0)));
