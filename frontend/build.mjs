import {writeFileSync} from "node:fs";
const origin = new URL(process.env.API_ORIGIN);
if (origin.protocol !== "https:") throw Error("Use an HTTPS API_ORIGIN");
writeFileSync("config.js", "window.API_ORIGIN = " + JSON.stringify(origin.origin) + ";\n");
