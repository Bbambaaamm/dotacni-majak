import { existsSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import { join, resolve } from "node:path";
import { platform } from "node:process";

import { euFundingRefreshConfig } from "./local_refresh_config.mjs";

const root = resolve(import.meta.dirname, "..");
const venv = join(root, ".venv");
const venvPython =
  platform === "win32"
    ? join(venv, "Scripts", "python.exe")
    : join(venv, "bin", "python");

function spawn(command, args, { quiet = false, shell = false } = {}) {
  return spawnSync(command, args, {
    cwd: root,
    stdio: quiet ? "ignore" : "inherit",
    shell,
  });
}

function requireSuccess(command, args, options = {}) {
  const result = spawn(command, args, options);
  if (result.status !== 0) process.exit(result.status ?? 1);
}

function detectPython() {
  const candidates =
    platform === "win32"
      ? [
          ["python", []],
          ["py", ["-3"]],
        ]
      : [
          ["python3", []],
          ["python", []],
        ];

  for (const [command, prefix] of candidates) {
    const result = spawn(command, [...prefix, "--version"], { quiet: true });
    if (result.status === 0) return { command, prefix };
  }
  throw new Error(
    "Python 3.11+ nebyl nalezen. Je potřeba pro source connectory a ingestion.",
  );
}

await mkdir(join(root, ".local"), { recursive: true });

if (!existsSync(venvPython)) {
  const python = detectPython();
  console.log("Vytvářím lokální Python prostředí .venv…");
  requireSuccess(python.command, [...python.prefix, "-m", "venv", ".venv"]);
}

console.log("Aktualizuji Python závislosti pro lokální source ingestion…");
requireSuccess(venvPython, [
  "-m",
  "pip",
  "install",
  "--disable-pip-version-check",
  "-q",
  "-e",
  "packages/source-sdk",
  "-e",
  "connectors/nsa",
  "-e",
  "connectors/plzensky",
  "-e",
  "connectors/dotaceeu",
  "-e",
  "connectors/eu-funding",
  "-e",
  "connectors/opzp",
  "-e",
  "connectors/irop",
  "-e",
  "connectors/optak",
  "-e",
  "connectors/khk",
]);

for (const region of [
  "jihocesky",
  "jihomoravsky",
  "karlovarsky",
  "liberecky",
  "moravskoslezsky",
  "olomoucky",
  "pardubicky",
  "plzensky",
  "praha",
  "stredocesky",
  "ustecky",
  "vysocina",
  "zlinsky",
]) {
  requireSuccess(venvPython, [
    "-m",
    "pip",
    "install",
    "--disable-pip-version-check",
    "-q",
    "-e",
    `connectors/${region}`,
  ]);
}

const {
  args: euFundingArgs,
  coverage: euFundingCoverage,
} = euFundingRefreshConfig();

const sources = [
  {
    code: "KHK",
    command: ["scripts/local_ingest_khk.py"],
    coverage: { mode: "full" },
  },
  // Regionální konektory: 13 generických regionálních profilů v
  // pipelines/ingestion/src/dotacni_majak_ingestion/regional_sources.py.
  // KHK má záměrně vlastní spustitelný script a izolovaný normalizer.
  {
    code: "JHC",
    command: ["scripts/local_ingest_regional.py", "JHC"],
    coverage: { mode: "full" },
  },
  {
    code: "JMK",
    command: ["scripts/local_ingest_regional.py", "JMK"],
    coverage: { mode: "full" },
  },
  {
    code: "KVK",
    command: ["scripts/local_ingest_regional.py", "KVK"],
    coverage: { mode: "full" },
  },
  {
    code: "LBK",
    command: ["scripts/local_ingest_regional.py", "LBK"],
    coverage: { mode: "full" },
  },
  {
    code: "MSK",
    command: ["scripts/local_ingest_regional.py", "MSK"],
    coverage: { mode: "full" },
  },
  {
    code: "OLK",
    command: ["scripts/local_ingest_regional.py", "OLK"],
    coverage: { mode: "full" },
  },
  {
    code: "PAK",
    command: ["scripts/local_ingest_regional.py", "PAK"],
    coverage: { mode: "full" },
  },
  {
    code: "PLK",
    command: ["scripts/local_ingest_regional.py", "PLK"],
    coverage: { mode: "full" },
  },
  {
    code: "PRAHA",
    command: ["scripts/local_ingest_regional.py", "PRAHA"],
    coverage: { mode: "full" },
  },
  {
    code: "STC",
    command: ["scripts/local_ingest_regional.py", "STC"],
    coverage: { mode: "full" },
  },
  {
    code: "ULK",
    command: ["scripts/local_ingest_regional.py", "ULK"],
    coverage: { mode: "full" },
  },
  {
    code: "VYS",
    command: ["scripts/local_ingest_regional.py", "VYS"],
    coverage: { mode: "full" },
  },
  {
    code: "ZLK",
    command: ["scripts/local_ingest_regional.py", "ZLK"],
    coverage: { mode: "full" },
  },
  {
    code: "NSA",
    command: ["scripts/local_ingest_nsa.py"],
    coverage: { mode: "full" },
  },
  {
    code: "PLK",
    command: ["scripts/local_ingest_plzensky.py"],
    coverage: { mode: "full" },
  },
  {
    code: "DOTACEEU",
    command: ["scripts/local_ingest_dotaceeu.py"],
    coverage: { mode: "partial", scope: "public_listing_and_available_calendar" },
  },
  {
    code: "OPZP",
    command: ["scripts/local_ingest_opzp.py"],
    coverage: { mode: "partial", scope: "public_html_listing" },
  },
  {
    code: "IROP",
    command: ["scripts/local_ingest_programme.py", "IROP"],
    coverage: { mode: "partial", scope: "public_listing_and_available_calendar" },
  },
  {
    code: "OPTAK",
    command: ["scripts/local_ingest_programme.py", "OPTAK", "--limit", "12"],
    coverage: { mode: "partial", scope: "public_listing_open_first", limit: 12 },
  },
  {
    code: "EU_FT",
    command: ["scripts/local_ingest_eu_funding.py", ...euFundingArgs],
    coverage: euFundingCoverage,
  },
];

const succeeded = [];
const failed = [];
const coverage = {};

for (const source of sources) {
  console.log(`\n=== ${source.code}: live refresh ===`);
  const refreshed = spawn(venvPython, source.command).status === 0;
  if (!refreshed) {
    failed.push({ source: source.code, stage: "trusted_refresh" });
    console.warn(
      `${source.code}: trusted fetch/publish selhal, zachovávám last-known-good data.`,
    );
    continue;
  }

  succeeded.push(source.code);
  coverage[source.code] = source.coverage ?? { mode: "full" };
}

const marker = {
  refreshedAt: new Date().toISOString(),
  succeeded,
  failed,
  coverage,
};
await writeFile(
  join(root, ".local", "data-refresh.json"),
  JSON.stringify(marker, null, 2) + "\n",
  "utf8",
);

console.log(`\nÚspěšné zdroje: ${succeeded.join(", ") || "žádné"}`);
if (coverage.EU_FT?.mode === "partial") {
  console.log(
    `EU_FT: lokální dev coverage je záměrně partial (${coverage.EU_FT.limit} záznamů max). ` +
      "Pro plný katalog nastavte DEV_EU_FUNDING_LIMIT=all.",
  );
}
if (failed.length) {
  console.warn("Selhané zdroje:", failed);
}

if (succeeded.length === 0) {
  process.exit(1);
}
// A partial source outage must not make a successful last-known-good refresh
// look like a total failure. Details remain in data-refresh.json and stdout.
