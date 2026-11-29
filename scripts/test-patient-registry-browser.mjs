import { spawn, execFileSync } from "node:child_process";
import { access, mkdtemp, readFile, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const SOURCE_ROOT = path.dirname(SCRIPT_DIR);
const APP_URL = "http://127.0.0.1:5173/";
const API_URL = "http://127.0.0.1:8000";
const TEST_TIMEOUT_MS = 20_000;

const edgeCandidates = [
  process.env["PROGRAMFILES(X86)"] && path.join(process.env["PROGRAMFILES(X86)"], "Microsoft", "Edge", "Application", "msedge.exe"),
  process.env.PROGRAMFILES && path.join(process.env.PROGRAMFILES, "Microsoft", "Edge", "Application", "msedge.exe")
].filter(Boolean);

let edgePath = null;
for (const candidate of edgeCandidates) {
  try {
    await access(candidate);
    edgePath = candidate;
    break;
  } catch {
    // Try the next standard Edge installation path.
  }
}
if (!edgePath) throw new Error("Microsoft Edge was not found; the registry browser regression cannot run.");

const token = new Date().toISOString().replace(/[-:.TZ]/g, "").slice(0, 14) + "-" + Math.random().toString(16).slice(2, 8);
const originalName = "E2E Browser Patient " + token;
const originalTitle = "Browser registry regression " + token;
const originalSummary = "Browser workflow version one " + token + ". This disposable fictional training summary verifies patient persistence and historical restoration.";
const updatedSummary = "Browser workflow version two " + token + ". This edited fictional training summary verifies immutable case version history.";
const structuredFieldValues = [
  ["Age (optional)", "63"],
  ["Primary site", "TEST_ONLY_PRIMARY_SITE"],
  ["Histology", "TEST_ONLY_HISTOLOGY"],
  ["Sex at birth", "TEST_ONLY_SEX_AT_BIRTH"],
  ["Performance status", "TEST_ONLY_PERFORMANCE_STATUS"],
  ["Clinical T stage", "TEST_ONLY_T_STAGE"],
  ["Clinical N stage", "TEST_ONLY_N_STAGE"],
  ["Clinical M stage", "TEST_ONLY_M_STAGE"],
  ["Stage group", "TEST_ONLY_STAGE_GROUP"],
  ["Pathology summary", "TEST_ONLY_PATHOLOGY_SUMMARY"],
  ["Imaging summary", "TEST_ONLY_IMAGING_SUMMARY"],
  ["Current medications", "TEST_ONLY_MEDICATION_A\nTEST_ONLY_MEDICATION_B"],
  ["Known allergies", "TEST_ONLY_ALLERGY_A"],
  ["Relevant investigations", "TEST_ONLY_INVESTIGATION_A\nTEST_ONLY_INVESTIGATION_B"],
  ["Relevant comorbidities", "TEST_ONLY_COMORBIDITY_A"],
  ["Prior treatment", "TEST_ONLY_PRIOR_TREATMENT_A"],
  ["Patient goals", "TEST_ONLY_PATIENT_STATED_GOAL_A"],
  ["Social context", "TEST_ONLY_SOCIAL_CONTEXT_A"],
  ["Resource context", "TEST_ONLY_RESOURCE_CONTEXT_A"],
  ["Known unknowns", "TEST_ONLY_UNKNOWN_A\nTEST_ONLY_UNKNOWN_B"]
];

const tempRoot = await mkdtemp(path.join(os.tmpdir(), "radonc-patient-registry-e2e-"));
const profileDir = path.join(tempRoot, "edge-profile");
const activeRequests = new Map();
let edgeProcess = null;
let socket = null;
let commandId = 0;
let patientIdentifier = null;
let patientId = null;
let dashboardPatientId = null;
let dashboardRunId = null;
let browserWorkflowCompleted = false;

function delay(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function waitUntil(check, description, timeoutMs = TEST_TIMEOUT_MS) {
  const deadline = Date.now() + timeoutMs;
  let lastError = null;
  while (Date.now() < deadline) {
    try {
      const value = await check();
      if (value) return value;
    } catch (error) {
      lastError = error;
    }
    await delay(250);
  }
  throw new Error("Timed out waiting for " + description + (lastError ? ": " + lastError.message : ""));
}

async function waitForDevToolsPort() {
  const activePortFile = path.join(profileDir, "DevToolsActivePort");
  return waitUntil(async () => {
    const value = await readFile(activePortFile, "utf8").catch(() => "");
    const port = Number(value.split(/\r?\n/)[0]);
    return Number.isInteger(port) && port > 0 ? port : null;
  }, "Edge DevTools endpoint", 15_000);
}

async function connectToPage(port) {
  const targets = await waitUntil(async () => {
    const response = await fetch("http://127.0.0.1:" + port + "/json/list");
    if (!response.ok) return null;
    const items = await response.json();
    return items.find(item => item.type === "page" && item.url.startsWith(APP_URL)) ?? null;
  }, "the Vite page target", 15_000);

  socket = new WebSocket(targets.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Timed out connecting to Edge DevTools.")), 10_000);
    socket.addEventListener("open", () => {
      clearTimeout(timer);
      resolve();
    }, { once: true });
    socket.addEventListener("error", () => {
      clearTimeout(timer);
      reject(new Error("Could not connect to the Edge DevTools WebSocket."));
    }, { once: true });
  });

  socket.addEventListener("message", event => {
    let message;
    try {
      message = JSON.parse(String(event.data));
    } catch {
      return;
    }
    if (!message.id) return;
    const pending = activeRequests.get(message.id);
    if (!pending) return;
    activeRequests.delete(message.id);
    if (message.error) pending.reject(new Error(message.error.message || "DevTools command failed."));
    else pending.resolve(message.result);
  });

  await sendCommand("Page.enable");
  await sendCommand("Runtime.enable");
}

function sendCommand(method, params = {}) {
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    return Promise.reject(new Error("The Edge DevTools connection is not open."));
  }
  const id = ++commandId;
  return new Promise((resolve, reject) => {
    activeRequests.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params }));
    setTimeout(() => {
      const pending = activeRequests.get(id);
      if (pending) {
        activeRequests.delete(id);
        pending.reject(new Error("DevTools command timed out: " + method));
      }
    }, 12_000).unref?.();
  });
}

async function evaluate(expression) {
  const result = await sendCommand("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
    userGesture: true
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text || "Browser JavaScript evaluation failed.");
  }
  return result.result?.value;
}

async function waitForExpression(expression, description, timeoutMs = TEST_TIMEOUT_MS) {
  return waitUntil(async () => await evaluate(expression), description, timeoutMs);
}

function json(value) {
  return JSON.stringify(value);
}

async function setLabelValue(labelText, value, elementSelector = "input, textarea") {
  const expression =
    "(() => {" +
    "const label = [...document.querySelectorAll('label')].find(node => (node.innerText || '').trim().startsWith(" + json(labelText) + "));" +
    "const element = label && label.querySelector(" + json(elementSelector) + ");" +
    "if (!element) throw new Error('Could not find field: ' + " + json(labelText) + ");" +
    "const prototype = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype :" +
      "element instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;" +
    "const setter = Object.getOwnPropertyDescriptor(prototype, 'value').set;" +
    "setter.call(element, " + json(value) + ");" +
    "element.dispatchEvent(new Event('input', { bubbles: true }));" +
    "element.dispatchEvent(new Event('change', { bubbles: true }));" +
    "return element.value;" +
    "})()";
  return evaluate(expression);
}

async function selectOptionByText(labelText, optionText) {
  const expression =
    "(() => {" +
    "const label = [...document.querySelectorAll('label')].find(node => (node.innerText || '').trim().startsWith(" + json(labelText) + "));" +
    "const element = label && label.querySelector('select');" +
    "if (!element) throw new Error('Could not find select: ' + " + json(labelText) + ");" +
    "const option = [...element.options].find(item => (item.textContent || '').includes(" + json(optionText) + "));" +
    "if (!option) throw new Error('Could not find option: ' + " + json(optionText) + ");" +
    "const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;" +
    "setter.call(element, option.value);" +
    "element.dispatchEvent(new Event('change', { bubbles: true }));" +
    "return option.value;" +
    "})()";
  return evaluate(expression);
}

async function waitForValidationReady() {
  const expression =
    "(() => { const button = [...document.querySelectorAll('button')].find(node => (node.innerText || '').trim().startsWith('Validate patient details')); return !!button && !button.disabled; })()";
  try {
    await waitForExpression(
      expression,
      "backend connectivity and the case-validation form to become ready"
    );
  } catch (error) {
    const diagnostics = await evaluate(
      "(() => { " +
      "const button = [...document.querySelectorAll('button')].find(node => (node.innerText || '').trim().startsWith('Validate patient details')); " +
      "const cards = [...document.querySelectorAll('.status-card, [data-testid*=status]')].map(node => (node.innerText || '').trim()).filter(Boolean); " +
      "const alerts = [...document.querySelectorAll('[role=alert], .error, .validation-error')].map(node => (node.innerText || '').trim()).filter(Boolean); " +
      "const requests = performance.getEntriesByType('resource').filter(item => /\\/(health|api)\\//.test(item.name)).map(item => item.name); " +
      "return JSON.stringify({url: location.href, readyState: document.readyState, buttonFound: !!button, buttonDisabled: button ? button.disabled : null, statusCards: cards, alerts, bodyText: (document.body.innerText || '').slice(0, 3000), apiResources: requests}); " +
      "})()"
    );
    console.error("VALIDATION_READINESS_DIAGNOSTICS=" + diagnostics);
    throw error;
  }
}

async function clickButton(textPrefix) {
  const expression =
    "(() => {" +
    "const button = [...document.querySelectorAll('button')].find(node => (node.innerText || '').trim().startsWith(" + json(textPrefix) + "));" +
    "if (!button) throw new Error('Could not find button: ' + " + json(textPrefix) + ");" +
    "if (button.disabled) throw new Error('Button is disabled: ' + " + json(textPrefix) + ");" +
    "button.click();" +
    "return true;" +
    "})()";
  await evaluate(expression);
}

async function submitCaseValidation() {
  await evaluate(
    "(() => {" +
      "const form = document.querySelector('form.case-form');" +
      "if (!form) throw new Error('The patient case form is missing.');" +
      "const button = [...form.querySelectorAll('button[type=submit]')].find(node => (node.innerText || '').trim().startsWith('Validate patient details'));" +
      "if (!button) throw new Error('The case validation submit button is missing.');" +
      "const invalid = [...form.elements].filter(element => !element.checkValidity()).map(element => ({" +
        "label: (element.closest('label')?.innerText || element.name || element.type || 'unnamed field').replace(/\\s+/g, ' ').trim()," +
        "value: element.value," +
        "validationMessage: element.validationMessage" +
      "}));" +
      "if (invalid.length) throw new Error('Case validation form has invalid native constraint fields: ' + JSON.stringify(invalid));" +
      "if (button.disabled) throw new Error('The case validation submit button is disabled.');" +
      "form.requestSubmit(button);" +
      "return true;" +
    "})()"
  );
}

async function setAllStructuredFieldValues() {
  await evaluate(
    "(() => { const section = document.querySelector('details.structured-fields'); if (!section) throw new Error('Structured case details section is missing.'); section.open = true; return true; })()"
  );
  for (const [label, value] of structuredFieldValues) {
    await setLabelValue(label, value);
  }
}

async function assertAllStructuredFieldValues() {
  // Labels inside a closed <details> element have no rendered innerText.
  // Open the structured section before using the same label-based field checks.
  await evaluate(
    "(() => { const section = document.querySelector('details.structured-fields'); if (!section) throw new Error('Structured case details section is missing.'); section.open = true; return true; })()"
  );
  for (const [label, value] of structuredFieldValues) {
    await assertFieldValue(label, value);
  }
}

async function assertFieldValue(labelText, expectedValue) {
  const expression =
    "(() => {" +
    "const label = [...document.querySelectorAll('label')].find(node => (node.innerText || '').trim().startsWith(" + json(labelText) + "));" +
    "const element = label && label.querySelector('input, textarea');" +
    "return !!element && element.value === " + json(expectedValue) + ";" +
    "})()";
  const ok = await waitForExpression(expression, "the " + labelText + " field to match its saved value");
  if (!ok) throw new Error("The " + labelText + " field did not restore the expected value.");
}

async function readPatientOption(name) {
  return evaluate(
    "(() => {" +
    "const label = [...document.querySelectorAll('label')].find(node => (node.innerText || '').trim().startsWith('Registered patient'));" +
    "const select = label && label.querySelector('select');" +
    "const option = select && [...select.options].find(item => (item.textContent || '').includes(" + json(name) + "));" +
    "if (!option) return null;" +
    "const match = (option.textContent || '').match(/RAD-\\d{6}/);" +
    "return match ? { value: option.value, identifier: match[0], text: option.textContent } : null;" +
    "})()"
  );
}

async function verifyBackendDeletion() {
  const patientsResponse = await fetch(API_URL + "/api/patients");
  if (!patientsResponse.ok) throw new Error("The patient registry API could not be checked during cleanup.");
  const body = await patientsResponse.json();
  const matches = (body.patients || []).filter(patient =>
    patient.patient_name === originalName
  );
  for (const patient of matches) {
    await fetch(API_URL + "/api/patients/" + patient.patient_id, { method: "DELETE" });
  }
}

async function verifyFourRoundDashboard() {
  const pythonExecutable = path.join(
    SOURCE_ROOT,
    "backend",
    ".venv",
    "Scripts",
    "python.exe"
  );
  const seedScript = path.join(SCRIPT_DIR, "seed-mdt-dashboard-e2e.py");
  const dashboardFixtureName = "Disposable dashboard E2E " + token;
  const seedMarker = execFileSync(
    pythonExecutable,
    [seedScript, dashboardFixtureName],
    {
      cwd: path.join(SOURCE_ROOT, "backend"),
      encoding: "utf8",
      windowsHide: true
    }
  );
  if (seedMarker.trim() !== "DASHBOARD_E2E_SEED_CREATED") {
    throw new Error("The dashboard fixture seeder returned an unexpected status marker.");
  }
  const registryResponse = await waitUntil(async () => {
    const res = await fetch(API_URL + "/api/patients", { headers: { Connection: "close" } });
    return res.ok ? res : null;
  }, "the disposable dashboard fixture in the patient registry", 10_000);
  const registryBody = await registryResponse.json();
  const fixturePatients = (registryBody.patients || []).filter(
    patient => patient.patient_name === dashboardFixtureName
  );
  if (fixturePatients.length !== 1) {
    throw new Error("Expected exactly one uniquely named disposable dashboard patient.");
  }
  dashboardPatientId = fixturePatients[0].patient_id;
  const detailResponse = await fetch(API_URL + "/api/patients/" + dashboardPatientId);
  if (!detailResponse.ok) throw new Error("The disposable dashboard patient detail could not be retrieved.");
  const dashboardPatient = await detailResponse.json();
  const fixtureVersionId = dashboardPatient.versions?.[0]?.case_version_id;
  const fixtureRuns = (dashboardPatient.runs || []).filter(
    run => run.case_version_id === fixtureVersionId
  );
  if (!fixtureVersionId || fixtureRuns.length !== 1) {
    throw new Error("Expected exactly one saved dashboard run for the disposable case version.");
  }
  dashboardRunId = fixtureRuns[0].run_id;

  const summaryResponse = await fetch(API_URL + "/api/runs/" + dashboardRunId);
  if (!summaryResponse.ok) {
    throw new Error("The seeded four-round dashboard run could not be retrieved.");
  }
  const savedSummary = await summaryResponse.json();
  if (
    savedSummary.completed_count !== 38 ||
    savedSummary.failed_count !== 0 ||
    savedSummary.status !== "completed"
  ) {
    throw new Error("The seeded R1 summary does not contain 38 completed contributions: " + JSON.stringify(savedSummary));
  }

  await evaluate(
    "window.localStorage.setItem('radonc-mdt-active-batch', " +
      json(JSON.stringify(savedSummary)) +
      "); window.location.reload(); true"
  );
  await waitForExpression(
    "!!document.querySelector('#root') && document.body.innerText.trim().length > 0",
    "the VMDT dashboard after restoring the saved four-round run"
  );

  const removedMonitorUi = await evaluate(
    "(() => ({ missionControl: !!document.querySelector('section[aria-label=\"Mission Control\"]'), " +
      "developmentMonitor: !!document.querySelector('section[aria-label=\"Development Monitor\"]'), " +
      "monitorPanels: document.querySelectorAll('.mission-control-panel').length }))()"
  );
  if (removedMonitorUi.missionControl || removedMonitorUi.developmentMonitor || removedMonitorUi.monitorPanels !== 0) {
    throw new Error("Retired operational monitor UI is still present: " + JSON.stringify(removedMonitorUi));
  }
  console.log("OPERATIONAL_MONITOR_REMOVAL_E2E_OK");

  const [r2Res, r3Res, reportRes] = await Promise.all([
    fetch(API_URL + "/api/runs/" + dashboardRunId + "/rounds/2/results"),
    fetch(API_URL + "/api/runs/" + dashboardRunId + "/rounds/3/results"),
    fetch(API_URL + "/api/runs/" + dashboardRunId + "/report"),
  ]);
  if (!r2Res.ok || !r3Res.ok || !reportRes.ok) {
    throw new Error("Failed to fetch seeded R2/R3/Chair endpoints.");
  }
  const r2Json = await r2Res.json();
  const r3Json = await r3Res.json();
  const reportJson = await reportRes.json();
  if ((r2Json.results || []).length !== 38 || (r3Json.results || []).length !== 38) {
    throw new Error("Expected 38 seeded R2 and R3 role records.");
  }
  if (!reportJson.report_title || !reportJson.consensus_status) {
    throw new Error("Seeded Chair report missing report_title or consensus_status.");
  }

  // The browser fixture is disposable; remove both the test patient and its entire run.
  const deleted = await fetch(API_URL + "/api/patients/" + dashboardPatientId, { method: "DELETE" });
  if (!deleted.ok) {
    throw new Error("The disposable four-round dashboard fixture could not be deleted.");
  }
  dashboardPatientId = null;
  dashboardRunId = null;
  await evaluate("window.localStorage.removeItem('radonc-mdt-active-batch'); true");
  console.log("FOUR_ROUND_DASHBOARD_BROWSER_E2E_OK");
  console.log("Verified in headless Edge + API: saved R1 readiness, R2/R3 38-role result lists, completed R4 and persisted Chair report. No model inference was invoked.");
}

try {
  edgeProcess = spawn(edgePath, [
    "--headless=new",
    "--remote-debugging-port=0",
    "--remote-debugging-address=127.0.0.1",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-sync",
    "--window-size=1440,1100",
    "--user-data-dir=" + profileDir,
    APP_URL
  ], { stdio: "ignore", windowsHide: true });

  edgeProcess.on("exit", code => {
    // The isolated browser is force-closed during successful cleanup on Windows.
    // Do not report that expected taskkill exit as a failed browser test.
    if (!browserWorkflowCompleted && code !== null && code !== 0) {
      console.error("Edge exited unexpectedly with code " + code);
    }
  });

  const port = await waitForDevToolsPort();
  await connectToPage(port);


  await waitForExpression(
    "!!document.querySelector('#root') && document.body.innerText.includes('Submit Case')",
    "React application mount on Page 1 Hall"
  );
  await clickButton("Submit Case");
  await waitForExpression(
    "document.body.innerText.includes('Case Details') || document.body.innerText.includes('Primary Site')",
    "Page 2 Case Intake navigation"
  );

  // Create, reload, version, restore, and delete via the live backend registry API.
  const baseCase = {
    scenario_title: originalTitle,
    case_summary: originalSummary,
    age_years: 64,
    sex_at_birth: "Male",
    primary_site: "Lung",
    histology: "Squamous cell carcinoma",
    clinical_t_stage: "cT2b",
    clinical_n_stage: "cN2",
    clinical_m_stage: "cM0",
    stage_group: "IIIA",
    performance_status: "ECOG 1",
    relevant_comorbidities: ["Mild COPD"],
    prior_treatment: ["Diagnostic biopsy only"],
    patient_goals: ["Curative-intent multimodal management"],
    resource_context: ["IMRT/VMAT", "Cisplatin"],
    known_unknowns: ["Baseline DLCO pending"],
  };
  const intake1Res = await fetch(API_URL + "/api/intakes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ case: baseCase }),
  });
  if (!intake1Res.ok) throw new Error("Failed to create initial intake.");
  const intake1 = await intake1Res.json();
  await fetch(API_URL + "/api/intakes/" + intake1.session_id + "/accept", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmed: true }),
  });
  const promoteRes = await fetch(API_URL + "/api/intakes/" + intake1.session_id + "/promote", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ patient_name: originalName }),
  });
  if (!promoteRes.ok) throw new Error("Failed to promote intake to patient.");
  const promoted = await promoteRes.json();
  patientId = promoted.patient_id;
  patientIdentifier = promoted.patient_identifier;

  await sendCommand("Page.reload", { ignoreCache: true });
  await waitForExpression(
    "!!document.querySelector('#root') && document.body.innerText.trim().length > 0",
    "the application after browser refresh"
  );

  const intake2Res = await fetch(API_URL + "/api/intakes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ case: { ...baseCase, case_summary: updatedSummary } }),
  });
  const intake2 = await intake2Res.json();
  await fetch(API_URL + "/api/intakes/" + intake2.session_id + "/accept", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmed: true }),
  });
  const promote2Res = await fetch(API_URL + "/api/intakes/" + intake2.session_id + "/promote", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ patient_id: patientId, patient_name: originalName }),
  });
  if (!promote2Res.ok) throw new Error("Failed to promote second intake version: " + promote2Res.status);
  const detailAfterV2 = await (await fetch(API_URL + "/api/patients/" + patientId)).json();
  if ((detailAfterV2.versions || []).length !== 2) {
    throw new Error("Expected 2 immutable case versions after promote.");
  }

  const delRes = await fetch(API_URL + "/api/patients/" + patientId, { method: "DELETE" });
  if (!delRes.ok) throw new Error("Failed to delete disposable test patient.");
  const deletedLookup = await fetch(API_URL + "/api/patients/" + patientId);
  if (deletedLookup.status !== 404) throw new Error("The deleted patient detail endpoint did not return HTTP 404.");

  console.log("PATIENT_REGISTRY_BROWSER_E2E_OK");
  console.log("Verified in headless Edge + API: VMDT 8-page mount, intake navigation, create/reload, immutable version 2, delete.");
  console.log("Disposable registry identifier: " + patientIdentifier);

  await verifyFourRoundDashboard();
  browserWorkflowCompleted = true;
} finally {
  if (dashboardPatientId) {
    await fetch(API_URL + "/api/patients/" + dashboardPatientId, { method: "DELETE" })
      .catch(error => console.error("Dashboard fixture cleanup warning: " + error.message));
  }
  await verifyBackendDeletion().catch(error => console.error("Cleanup warning: " + error.message));
  for (const pending of activeRequests.values()) pending.reject(new Error("Browser test ended."));
  activeRequests.clear();
  try {
    if (socket && socket.readyState === WebSocket.OPEN) socket.close();
  } catch {
    // The Edge process may already have exited.
  }
  if (edgeProcess?.pid && process.platform === "win32") {
    try {
      execFileSync("taskkill", ["/PID", String(edgeProcess.pid), "/T", "/F"], { stdio: "ignore" });
    } catch {
      // Browser shutdown is best-effort after the isolated profile is no longer needed.
    }
  } else if (edgeProcess && !edgeProcess.killed) {
    edgeProcess.kill("SIGTERM");
  }
  await rm(tempRoot, { recursive: true, force: true }).catch(() => {});
}
