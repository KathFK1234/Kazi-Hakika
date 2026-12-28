// Railway infrastructure for Kazi Hakika: one web service, one daily cron
// job and one Postgres. Preview with `railway config plan`, apply with
// `railway config apply`. Variables are unmanaged: this file never sets or
// deletes them. They are set with `railway variables` (README "Deploy
// (Railway)" lists them), so no secret ever lives here.
//
// WARNING: READ THE PLAN BEFORE `railway config apply`. Railway CLIs 5.71 to
// 5.81 planned
//   ~ Update Postgres deploy.sleepApplication (true → null)
// because postgres() below can't hold that setting (SDK 3.20.3 to 3.26.0
// take only region/volume). CLI 5.89.4 no longer plans it (checked
// 2026-12-24, SDK 3.22.0, 3.23.1 and 3.26.0). If a plan shows that line, applying
// would switch Postgres sleep OFF and Postgres would be billed around the
// clock. Apply has no flag to skip one change: answer no at the prompt
// (never pass --yes) and nothing changes. If you must apply another change
// anyway, turn Serverless back on for Postgres straight after (README
// "Deploy (Railway)").
import { defineRailway, github, postgres, project, service } from "railway/iac";

const REPO = "KathFK1234/Kazi-Hakika";
// Amsterdam: the closest Railway region to Nairobi.
const REGION = "europe-west4-drams3a";
const DOMAIN = "kazi-hakika.up.railway.app";

// Cost caps per container (README "Cost guardrails").
const LIMITS = { containers: { cpu: 0.5, memoryBytes: 512 * 1024 * 1024 } };

// Only changes that reach the image trigger a rebuild.
const WATCH = [
  "Dockerfile",
  "requirements.txt",
  "alembic.ini",
  "app/**",
  "migrations/**",
  "scripts/**",
  "web/**",
  // Vitest files never reach the image.
  "!web/**/*.test.ts",
  "!web/**/*.test.tsx",
  "!web/src/test/**",
];

// Deploy only once GitHub's checks (CI) pass on the commit.
const source = github(REPO, { branch: "main", checkSuites: true });
const build = { builder: "DOCKERFILE" as const, dockerfilePath: "Dockerfile", watchPatterns: WATCH };

export default defineRailway(() => {
  // Postgres sleeps when idle too (Serverless). postgres() takes no deploy
  // settings, so that was set once through Railway's API; see README. This is
  // why CLIs 5.71 to 5.81 planned sleepApplication true → null (warning at the
  // top of this file); 5.89.4 plans nothing here.
  const db = postgres("Postgres", { region: REGION });

  const web = service("web", {
    source,
    build,
    deploy: {
      // Image default: scripts/start-web.sh (migrate as owner, then serve).
      healthcheckPath: "/health",
      healthcheckTimeout: 120,
      sleepApplication: true,
      // Restarts on failure (Railway's default policy), at most 3 times.
      restartPolicyMaxRetries: 3,
      limitOverride: LIMITS,
    },
    replicas: { [REGION]: 1 },
    networking: { serviceDomains: { [DOMAIN]: { port: 8000 } } },
  });

  const daily = service("daily", {
    source,
    build,
    deploy: {
      startCommand: "python -m app.jobs.daily",
      // 03:00 UTC is 06:00 in Nairobi. Runs, sends, exits.
      cronSchedule: "0 3 * * *",
      restartPolicyType: "NEVER",
      limitOverride: LIMITS,
    },
    replicas: { [REGION]: 1 },
  });

  return project("kazi-hakika", {
    variables: { managed: false },
    resources: [db, web, daily],
  });
});
