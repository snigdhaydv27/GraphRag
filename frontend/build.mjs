import {copyFileSync,mkdirSync,writeFileSync} from "node:fs";
const origin = new URL(process.env.API_ORIGIN);
if (origin.protocol !== "https:" || origin.username || origin.password || origin.search || origin.hash || origin.pathname !== "/") throw Error("Use an HTTPS API_ORIGIN without credentials or a path");
mkdirSync("dist",{recursive:true});
for (const name of ["index.html","style.css","app.js","httpx-license.txt"]) {
  copyFileSync(name,"dist/"+name);
}
writeFileSync("dist/config.js", "window.API_ORIGIN = " + JSON.stringify(origin.origin) + ";\n");
