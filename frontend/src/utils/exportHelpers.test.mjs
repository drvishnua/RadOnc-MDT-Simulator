import test from "node:test";
import assert from "node:assert/strict";
import { buildExportFilenameBase, buildRoundsPayload } from "./vmdtRoster.ts";

function makeSampleCase(overrides = {}) {
  return {
    id: "case-1",
    caseCode: "MDT-2026-8046",
    patientName: "Ram",
    ageSex: "54/M",
    primarySite: "Larynx (Glottis)",
    diagnosis: "Larynx (Glottis) SCC",
    stage: "Stage II",
    status: "Completed",
    createdAt: "2026-12-08",
    consensusPercent: 92,
    primaryRecommendation: "Definitive larynx-preserving RT.",
    clinicalRationale: ["T2N0M0 glottic larynx"],
    radiationPlan: "66 Gy in 30 fx",
    systemicPlan: "None",
    surgicalPlan: "Salvage only",
    evidenceSummary: "RTOG 9512",
    dissentingViews: [],
    followUpPlan: ["3-monthly laryngoscopy"],
    specialtyWeighting: [],
    participatingAgents: [
      {
        id: "RO-01",
        name: "Guideline Radiation Oncologist",
        specialty: "Radiation Oncology",
        position: "supports",
        conclusion: "You are the Guideline-Focused Radiation Oncologist.",
        status: "completed",
      },
    ],
    ...overrides,
  };
}

test("buildExportFilenameBase formats NAME_AGE-SEX_DIAGNOSIS and sanitizes forbidden chars", () => {
  const c = makeSampleCase();
  assert.equal(buildExportFilenameBase(c), "Ram_54-M_Larynx-Glottis-SCC");

  const blankName = makeSampleCase({
    patientName: "",
    diagnosis: "Ca: Glottis / T2N0M0?",
  });
  assert.equal(buildExportFilenameBase(blankName), "MDT-2026-8046_54-M_Ca-Glottis-T2N0M0");
});

test("buildRoundsPayload includes real Round 1-3 statements and excludes system prompts", () => {
  const c = makeSampleCase({
    roundTranscripts: {
      1: {
        "RO-01": {
          status: "completed",
          conclusion: "Definitive RT recommended for cT2N0M0 glottic larynx.",
          statement: "Round 1 statement: Definitive RT recommended.",
        },
        "RO-02": {
          status: "completed",
          conclusion: "You are the Physics-Oriented Radiation Oncologist.",
          statement: "You are the Physics-Oriented Radiation Oncologist.",
        },
      },
      2: {
        "RO-01": {
          status: "completed",
          stanceStatus: "unchanged",
          conclusion: "Maintains definitive RT.",
          statement: "Round 2 debate: Maintains definitive RT over TLM.",
        },
      },
      3: {
        "RO-01": {
          status: "completed",
          stanceStatus: "supports",
          conclusion: "Final stance: 66 Gy / 30 fx IMRT.",
          statement: "Round 3 final stance: 66 Gy / 30 fx IMRT.",
        },
      },
    },
  });

  const rounds = buildRoundsPayload(c);
  assert.deepEqual(
    rounds.map((r) => r.roundNumber),
    [1, 2, 3],
  );
  assert.equal(rounds[0].agents.length, 1);
  assert.equal(rounds[0].agents[0].agentId, "RO-01");
  assert.ok(!rounds[0].agents[0].statement.startsWith("You are the "));
  assert.match(rounds[1].agents[0].statement, /Round 2 debate/);
  assert.match(rounds[2].agents[0].statement, /Round 3 final stance/);
});
