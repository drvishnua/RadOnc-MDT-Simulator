import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { AnimatePresence, motion } from "framer-motion";
import { AlertCircle, Pause, Play, RotateCcw, Sparkles, X } from "lucide-react";
import DoctorAvatar from "./DoctorAvatar.js";
import {
  buildRealisticClinicianMesh,
  createContactShadowTexture,
  createFlutedWallTexture,
  createSpotAlphaTexture,
  createStageFloorTexture,
  createSurfaceBumpTexture,
} from "./auditorium3dBuilders.js";
import { TEAM_DEFINITIONS } from "../../utils/vmdtRoster.js";
import {
  DEFAULT_TEAMS,
  type AgentSeatStatus,
  type CameraPanMode,
  type SeatRedFlagMeta,
  type TeamId,
  type VmdtAgentConfig,
} from "../../virtualMdtTypes.js";

export interface Auditorium3DProps {
  mode: "hall" | "live";
  agents: VmdtAgentConfig[];
  cameraPanMode?: CameraPanMode;
  seatStatuses?: Record<string, AgentSeatStatus>;
  seatConclusions?: Record<string, string>;
  seatErrors?: Record<string, string>;
  seatRedFlags?: Record<string, SeatRedFlagMeta>;
  activeSpeakerId?: string | null;
  selectedAgentId?: string | null;
  onSelectAgent?: (agentId: string | null) => void;
  onRunFirst?: (agentId: string) => void;
  onRetryAgent?: (agentId: string) => void;
  onPauseAgent?: (agentId: string) => void;
  isSimulationRunning?: boolean;
}

interface SeatPlacement {
  agent: VmdtAgentConfig;
  worldPos: THREE.Vector3;
  tierIndex: number;
}

interface WedgePlacement {
  teamId: TeamId;
  label: string;
  a0: number;
  a1: number;
  aMid: number;
  labelWorldPos: THREE.Vector3;
}

interface ScreenPoint {
  x: number;
  y: number;
}

const STATUS_HEX: Record<AgentSeatStatus, number> = {
  idle: 0x38bdf8,
  queued: 0xf59e0b,
  running: 0x3b82f6,
  completed: 0x10b981,
  failed: 0xef4444,
  paused: 0x94a3b8,
};

const STATUS_LABEL: Record<AgentSeatStatus, string> = {
  idle: "ready",
  queued: "queued",
  running: "active speaker",
  completed: "completed",
  failed: "failed",
  paused: "paused",
};

const ARC_CENTER_Z = -4.6;
const MIN_ANGLE_DEG = -68;
const MAX_ANGLE_DEG = 68;

function degToRad(deg: number): number {
  return (deg * Math.PI) / 180;
}

function polarToWorld(angleDeg: number, radius: number, y: number): THREE.Vector3 {
  const rad = degToRad(angleDeg);
  return new THREE.Vector3(
    Math.sin(rad) * radius,
    y,
    ARC_CENTER_Z + Math.cos(rad) * radius
  );
}

function buildTierSectorGeometry(
  rInner: number,
  rOuter: number,
  a0Deg: number,
  a1Deg: number,
  height: number,
  segments = 24
): THREE.BufferGeometry {
  const shape = new THREE.Shape();
  const a0 = degToRad(a0Deg);
  const a1 = degToRad(a1Deg);

  // Shape is in XY, we extrude along +Z then rotate X by -PI/2 so XY -> X, -Z
  // Using polar angle from +Y axis: x = sin(a)*r, y = -cos(a)*r so after rotateX(-PI/2) z = +cos(a)*r
  for (let i = 0; i <= segments; i += 1) {
    const t = i / segments;
    const a = a0 + t * (a1 - a0);
    const x = Math.sin(a) * rInner;
    const y = -Math.cos(a) * rInner;
    if (i === 0) shape.moveTo(x, y);
    else shape.lineTo(x, y);
  }
  for (let i = segments; i >= 0; i -= 1) {
    const t = i / segments;
    const a = a0 + t * (a1 - a0);
    const x = Math.sin(a) * rOuter;
    const y = -Math.cos(a) * rOuter;
    shape.lineTo(x, y);
  }
  shape.closePath();

  const geom = new THREE.ExtrudeGeometry(shape, {
    depth: height,
    bevelEnabled: false,
    curveSegments: segments,
  });
  geom.rotateX(-Math.PI / 2);
  return geom;
}

export const Auditorium3D: React.FC<Auditorium3DProps> = ({
  mode,
  agents,
  cameraPanMode = "auto",
  seatStatuses = {},
  seatConclusions = {},
  seatErrors = {},
  seatRedFlags = {},
  activeSpeakerId = null,
  selectedAgentId = null,
  onSelectAgent,
  onRunFirst,
  onRetryAgent,
  onPauseAgent,
  isSimulationRunning = false,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [webglError, setWebglError] = useState(false);
  const [hoveredTeam, setHoveredTeam] = useState<TeamId | null>(null);
  const [focusedTeam, setFocusedTeam] = useState<TeamId | null>(null);
  const [hoveredAgentId, setHoveredAgentId] = useState<string | null>(null);
  const [pinnedAgentId, setPinnedAgentId] = useState<string | null>(null);
  const [seatCoords, setSeatCoords] = useState<Record<string, ScreenPoint>>({});
  const [labelCoords, setLabelCoords] = useState<Record<string, ScreenPoint>>({});
  const [sliderPan, setSliderPan] = useState<{ x: number; y: number; zoom: number }>({
    x: 0,
    y: 0,
    zoom: 0,
  });
  const [sliderControlsOpen, setSliderControlsOpen] = useState(false);

  const [touchDetected, setTouchDetected] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    const anyCoarse = window.matchMedia?.("(any-pointer: coarse)")?.matches ?? false;
    const coarse = window.matchMedia?.("(pointer: coarse)")?.matches ?? false;
    const hasTouchPoints = (navigator.maxTouchPoints ?? 0) > 0 || "ontouchstart" in window;
    const mobileUa = /Android|iPhone|iPad|iPod|Tablet|Mobile/i.test(navigator.userAgent || "");
    return anyCoarse || coarse || hasTouchPoints || mobileUa;
  });

  useEffect(() => {
    if (touchDetected) return;
    const onFirstTouch = () => setTouchDetected(true);
    window.addEventListener("touchstart", onFirstTouch, { passive: true, once: true });
    return () => window.removeEventListener("touchstart", onFirstTouch);
  }, [touchDetected]);

  const effectivePanMode: "mouse" | "slider" =
    cameraPanMode === "auto" ? (touchDetected ? "slider" : "mouse") : cameraPanMode;

  // Keep latest props in refs for the animation/raycast loop
  const hoveredAgentRef = useRef<string | null>(null);
  const pinnedAgentRef = useRef<string | null>(null);
  const focusedTeamRef = useRef<TeamId | null>(null);
  const isPopoverHoveredRef = useRef<boolean>(false);
  const hoverLeaveTimerRef = useRef<number | null>(null);
  const frozenPopoverPosRef = useRef<{
    agentId: string;
    left: number;
    top: number;
    flipBelow: boolean;
  } | null>(null);
  const selectedAgentRef = useRef<string | null>(selectedAgentId);
  const activeSpeakerRef = useRef<string | null>(activeSpeakerId);
  const seatStatusesRef = useRef<Record<string, AgentSeatStatus>>(seatStatuses);
  const modeRef = useRef<"hall" | "live">(mode);
  const effectivePanModeRef = useRef<"mouse" | "slider">(effectivePanMode);
  const sliderPanRef = useRef<{ x: number; y: number; zoom: number }>(sliderPan);

  hoveredAgentRef.current = hoveredAgentId;
  pinnedAgentRef.current = pinnedAgentId;
  focusedTeamRef.current = focusedTeam;
  selectedAgentRef.current = selectedAgentId;
  activeSpeakerRef.current = activeSpeakerId;
  seatStatusesRef.current = seatStatuses;
  modeRef.current = mode;
  effectivePanModeRef.current = effectivePanMode;
  sliderPanRef.current = sliderPan;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        isPopoverHoveredRef.current = false;
        frozenPopoverPosRef.current = null;
        if (hoverLeaveTimerRef.current !== null) {
          window.clearTimeout(hoverLeaveTimerRef.current);
          hoverLeaveTimerRef.current = null;
        }
        setPinnedAgentId(null);
        setHoveredAgentId(null);
        setFocusedTeam(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const activeAgents = useMemo(() => agents.filter((a) => a.active), [agents]);

  const { seats, wedges, dividerAngles } = useMemo(() => {
    const teams = DEFAULT_TEAMS;
    const totalSpan = MAX_ANGLE_DEG - MIN_ANGLE_DEG;

    const teamGroups = teams.map((teamId) => ({
      teamId,
      members: activeAgents.filter((a) => a.teamId === teamId),
    }));
    const weights = teamGroups.map((g) => Math.max(5.2, g.members.length + 1.8));
    const totalWeight = weights.reduce((acc, w) => acc + w, 0);

    const tierRadii = [5.4, 7.7, 10.0];
    const tierHeights = [0.2, 0.72, 1.28];

    const computedSeats: SeatPlacement[] = [];
    const computedWedges: WedgePlacement[] = [];
    const dividers: number[] = [MIN_ANGLE_DEG];

    let angleCursor = MIN_ANGLE_DEG;
    teamGroups.forEach(({ teamId, members }, idx) => {
      const wedgeSpan = (weights[idx] / totalWeight) * totalSpan;
      const a0 = angleCursor;
      const a1 = a0 + wedgeSpan;
      const aMid = (a0 + a1) / 2;
      angleCursor = a1;
      dividers.push(a1);

      const len = members.length;
      const rowCaps =
        len <= 2
          ? [len]
          : len === 3
            ? [1, 2]
            : len <= 6
              ? [1, 2, len - 3]
              : len <= 9
                ? [2, 3, len - 5]
                : [2, 4, len - 6];

      let seatCursor = 0;
      rowCaps.forEach((cap, rowIndex) => {
        const countInRow = Math.min(cap, Math.max(0, members.length - seatCursor));
        if (countInRow === 0) return;

        const tierIdx = rowCaps.length === 1 ? 1 : rowCaps.length === 2 ? rowIndex + 1 : rowIndex;
        const radius = tierRadii[tierIdx];
        const y = tierHeights[tierIdx];
        // Guarantee >= 0.48 world-unit clearance from every radial divider line
        const minClearanceDeg = (Math.asin(Math.min(0.85, 0.48 / radius)) * 180) / Math.PI;
        const marginDeg = Math.min(wedgeSpan * 0.28, minClearanceDeg);
        const usableSpan = Math.max(1.5, wedgeSpan - marginDeg * 2);

        for (let i = 0; i < countInRow; i += 1) {
          const agent = members[seatCursor];
          seatCursor += 1;
          const frac = countInRow === 1 ? 0.5 : i / (countInRow - 1);
          const seatAngle = a0 + marginDeg + frac * usableSpan;
          computedSeats.push({
            agent,
            worldPos: polarToWorld(seatAngle, radius, y),
            tierIndex: tierIdx,
          });
        }
      });

      computedWedges.push({
        teamId,
        label: TEAM_DEFINITIONS[teamId].shortLabel,
        a0,
        a1,
        aMid,
        labelWorldPos: polarToWorld(aMid, 11.35, 1.3),
      });
    });

    return { seats: computedSeats, wedges: computedWedges, dividerAngles: dividers };
  }, [activeAgents]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    } catch {
      setWebglError(true);
      return;
    }

    const width = container.clientWidth || window.innerWidth;
    const height = container.clientHeight || window.innerHeight;
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.08;
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const pmremGenerator = new THREE.PMREMGenerator(renderer);
    const envTexture = pmremGenerator.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environment = envTexture;

    const camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 100);
    const baseCamPos =
      mode === "hall"
        ? new THREE.Vector3(0, 10.2, 17.6)
        : new THREE.Vector3(0, 9.6, 16.4);
    const lookTarget =
      mode === "hall"
        ? new THREE.Vector3(0, 1.05, -1.4)
        : new THREE.Vector3(0, 1.25, -1.6);
    camera.position.copy(baseCamPos);
    camera.lookAt(lookTarget);

    const spotAlphaTex = createSpotAlphaTexture();
    const stageFloorTex = createStageFloorTexture();
    const flutedWallTex = createFlutedWallTexture();
    const contactShadowTex = createContactShadowTexture();
    const surfaceBumpTex = createSurfaceBumpTexture();

    // Theme-aware materials
    const isDarkNow = () => document.documentElement.classList.contains("dark");
    const sceneBgDark = new THREE.Color(0x060a13);
    const sceneBgLight = new THREE.Color(0xe6edf5);

    const floorMat = new THREE.MeshStandardMaterial({ roughness: 0.78, metalness: 0.12 });
    const tierEvenMat = new THREE.MeshStandardMaterial({
      map: stageFloorTex,
      bumpMap: surfaceBumpTex,
      bumpScale: 0.015,
      roughness: 0.62,
      metalness: 0.22,
    });
    const tierOddMat = new THREE.MeshStandardMaterial({
      map: stageFloorTex,
      bumpMap: surfaceBumpTex,
      bumpScale: 0.015,
      roughness: 0.62,
      metalness: 0.22,
    });
    const stageMat = new THREE.MeshStandardMaterial({
      map: stageFloorTex,
      bumpMap: surfaceBumpTex,
      bumpScale: 0.012,
      roughness: 0.36,
      metalness: 0.3,
    });
    const backdropMat = new THREE.MeshStandardMaterial({
      map: flutedWallTex,
      bumpMap: flutedWallTex,
      bumpScale: 0.04,
      roughness: 0.56,
      metalness: 0.18,
    });
    const stageRimMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
    const dividerStripMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.85 });
    const tierTrimMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.5 });
    const pillarGlowMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.35 });
    const spotlightMat = new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0.16,
      alphaMap: spotAlphaTex,
      side: THREE.DoubleSide,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });

    const ambientLight = new THREE.AmbientLight(0xffffff, 0.7);
    scene.add(ambientLight);

    const keyLight = new THREE.DirectionalLight(0xe0f2fe, 1.5);
    keyLight.position.set(4, 14, 9);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.width = 1024;
    keyLight.shadow.mapSize.height = 1024;
    scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x818cf8, 0.85);
    rimLight.position.set(-8, 10, -8);
    scene.add(rimLight);

    const stagePointLight = new THREE.PointLight(0x38bdf8, 2.2, 18);
    stagePointLight.position.set(0, 4.2, -5.2);
    scene.add(stagePointLight);

    const applyThemeToScene = (dark: boolean) => {
      const bg = dark ? sceneBgDark : sceneBgLight;
      scene.background = bg;
      scene.fog = new THREE.FogExp2(bg.getHex(), dark ? 0.02 : 0.012);
      floorMat.color.setHex(dark ? 0x090f1d : 0xd2dce8);
      tierEvenMat.color.setHex(dark ? 0x111c33 : 0xe2e8f0);
      tierOddMat.color.setHex(dark ? 0x182744 : 0xcbd7e6);
      stageMat.color.setHex(dark ? 0x1c2d4d : 0xb8c7da);
      backdropMat.color.setHex(dark ? 0x121e36 : 0xa5b6cc);
      stageRimMat.color.setHex(dark ? 0x38bdf8 : 0x2563eb);
      dividerStripMat.color.setHex(dark ? 0x818cf8 : 0x475569);
      dividerStripMat.opacity = dark ? 0.85 : 0.72;
      tierTrimMat.color.setHex(dark ? 0x38bdf8 : 0x64748b);
      tierTrimMat.opacity = dark ? 0.42 : 0.65;
      pillarGlowMat.color.setHex(dark ? 0x38bdf8 : 0x3b82f6);
      pillarGlowMat.opacity = dark ? 0.32 : 0.28;
      spotlightMat.color.setHex(dark ? 0x38bdf8 : 0x3b82f6);
      spotlightMat.blending = dark ? THREE.AdditiveBlending : THREE.NormalBlending;
      spotlightMat.opacity = dark ? 0.14 : 0.075;
      spotlightMat.needsUpdate = true;
      ambientLight.intensity = dark ? 0.55 : 0.92;
      keyLight.intensity = dark ? 1.55 : 1.3;
      stagePointLight.intensity = dark ? 2.6 : 0.9;
      scene.environmentIntensity = dark ? 0.48 : 0.72;
    };
    applyThemeToScene(isDarkNow());

    const themeObserver = new MutationObserver(() => {
      applyThemeToScene(isDarkNow());
    });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

    // Seamless auditorium hall floor (eliminates circular horizon cutoff)
    const hallFloor = new THREE.Mesh(new THREE.PlaneGeometry(140, 140), floorMat);
    hallFloor.rotation.x = -Math.PI / 2;
    hallFloor.position.y = -0.02;
    hallFloor.receiveShadow = true;
    scene.add(hallFloor);

    // 3 Stepped Semi-Circular Amphitheater Tiers per Team Wedge (alternating subtle contrast)
    const tierConfigs = [
      { rIn: 4.3, rOut: 6.55, h: 0.2 },
      { rIn: 6.55, rOut: 8.85, h: 0.72 },
      { rIn: 8.85, rOut: 11.15, h: 1.28 },
    ];
    const wedgeEntries: Array<{
      mesh: THREE.Mesh;
      teamId: TeamId;
      mat: THREE.MeshStandardMaterial;
    }> = [];
    wedges.forEach((w, wIdx) => {
      const baseMat = wIdx % 2 === 0 ? tierEvenMat : tierOddMat;
      const mat = baseMat.clone();
      const aStart = wIdx === 0 ? w.a0 - 2 : w.a0;
      const aEnd = wIdx === wedges.length - 1 ? w.a1 + 2 : w.a1;
      tierConfigs.forEach((tc) => {
        const geom = buildTierSectorGeometry(tc.rIn, tc.rOut, aStart, aEnd, tc.h, 14);
        const mesh = new THREE.Mesh(geom, mat);
        mesh.position.z = ARC_CENTER_Z;
        mesh.receiveShadow = true;
        mesh.userData = { teamId: w.teamId };
        scene.add(mesh);
        wedgeEntries.push({ mesh, teamId: w.teamId, mat });
      });
    });
    const wedgeMeshes = wedgeEntries.map((entry) => entry.mesh);

    // Stepped Tier Edge Arc Trims
    [
      { r: 4.32, y: 0.21 },
      { r: 6.55, y: 0.73 },
      { r: 8.85, y: 1.29 },
      { r: 11.13, y: 1.29 },
    ].forEach((edge) => {
      const trimGeom = buildTierSectorGeometry(edge.r - 0.025, edge.r + 0.025, MIN_ANGLE_DEG - 2, MAX_ANGLE_DEG + 2, 0.02, 48);
      const trimMesh = new THREE.Mesh(trimGeom, tierTrimMat);
      trimMesh.position.set(0, edge.y - 0.01, ARC_CENTER_Z);
      scene.add(trimMesh);
    });

    // 3D Architectural Aisle Divider Strips Between Teams (flat radial strips + upright riser plates)
    const addHorizontalAisle = (p1: THREE.Vector3, p2: THREE.Vector3) => {
      const len = p1.distanceTo(p2);
      const strip = new THREE.Mesh(new THREE.BoxGeometry(0.045, 0.022, len), dividerStripMat);
      strip.position.copy(p1).add(p2).multiplyScalar(0.5);
      strip.lookAt(p2);
      scene.add(strip);
    };
    const addVerticalRiser = (pos: THREE.Vector3, yBottom: number, yTop: number, angDeg: number) => {
      const height = Math.max(0.05, yTop - yBottom);
      const riser = new THREE.Mesh(new THREE.BoxGeometry(0.045, height, 0.03), dividerStripMat);
      riser.position.set(pos.x, (yBottom + yTop) / 2, pos.z);
      riser.rotation.y = degToRad(angDeg);
      scene.add(riser);
    };
    dividerAngles.forEach((ang) => {
      const t1a = polarToWorld(ang, 4.3, 0.21);
      const t1b = polarToWorld(ang, 6.55, 0.21);
      const t2a = polarToWorld(ang, 6.55, 0.73);
      const t2b = polarToWorld(ang, 8.85, 0.73);
      const t3a = polarToWorld(ang, 8.85, 1.29);
      const t3b = polarToWorld(ang, 11.15, 1.29);
      addHorizontalAisle(t1a, t1b);
      addVerticalRiser(t1b, 0.21, 0.73, ang);
      addHorizontalAisle(t2a, t2b);
      addVerticalRiser(t2b, 0.73, 1.29, ang);
      addHorizontalAisle(t3a, t3b);
    });

    // 3D Proscenium Stage Platform + Backstage Wall + Curved Apron + Stepped Side Stairs
    const stageMain = new THREE.Mesh(new THREE.BoxGeometry(15.2, 0.78, 4.6), stageMat);
    stageMain.position.set(0, 0.39, -6.2);
    stageMain.receiveShadow = true;
    scene.add(stageMain);

    // Backstage Architectural Proscenium Wall & Side Wing Panels
    const backWall = new THREE.Mesh(new THREE.BoxGeometry(13.6, 5.4, 0.35), backdropMat);
    backWall.position.set(0, 3.1, -8.35);
    backWall.receiveShadow = true;
    scene.add(backWall);

    [-1, 1].forEach((side) => {
      const wingWall = new THREE.Mesh(new THREE.BoxGeometry(3.2, 5.2, 0.35), backdropMat);
      wingWall.position.set(side * 7.8, 3.0, -7.4);
      wingWall.rotation.y = side * -0.42;
      scene.add(wingWall);

      const pillarGlow = new THREE.Mesh(new THREE.BoxGeometry(0.08, 4.8, 0.12), pillarGlowMat);
      pillarGlow.position.set(side * 6.55, 3.0, -8.1);
      scene.add(pillarGlow);
    });

    // Curved front stage apron
    const apronGeom = new THREE.CylinderGeometry(3.85, 4.1, 0.68, 44, 1, false, -Math.PI / 2, Math.PI);
    const apron = new THREE.Mesh(apronGeom, stageMat);
    apron.position.set(0, 0.34, -4.05);
    apron.scale.set(1.42, 1, 0.46);
    apron.receiveShadow = true;
    scene.add(apron);

    // 3D Glowing Tube Stage Edge Rim
    const rimArcPts: THREE.Vector3[] = [];
    for (let i = 0; i <= 40; i += 1) {
      const a = -Math.PI / 2 + (i / 40) * Math.PI;
      rimArcPts.push(new THREE.Vector3(Math.sin(a) * 3.92 * 1.42, 0.68, -4.05 + Math.cos(a) * 3.92 * 0.46));
    }
    const rimCurve = new THREE.CatmullRomCurve3(rimArcPts);
    const stageRimMesh = new THREE.Mesh(new THREE.TubeGeometry(rimCurve, 44, 0.032, 8, false), stageRimMat);
    scene.add(stageRimMesh);

    // Stepped side wings (left & right stairs)
    [-1, 1].forEach((side) => {
      [0, 1, 2].forEach((step) => {
        const stair = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.18, 1.3 - step * 0.22), stageMat);
        stair.position.set(side * (6.2 + step * 0.45), 0.1 + step * 0.18, -4.3 - step * 0.15);
        scene.add(stair);
      });
    });

    // Overhead Truss, 3D Spotlight Fixtures, Volumetric Cones & Stage Light Pools
    const trussMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.4, metalness: 0.75 });
    const trussBar = new THREE.Mesh(new THREE.BoxGeometry(10.5, 0.14, 0.18), trussMat);
    trussBar.position.set(0, 8.65, -5.0);
    scene.add(trussBar);

    [-3.6, 0, 3.6].forEach((sx) => {
      const fixture = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.24, 0.45, 16), trussMat);
      fixture.position.set(sx, 8.45, -5.0);
      fixture.rotation.z = sx * -0.05;
      scene.add(fixture);

      const cone = new THREE.Mesh(new THREE.ConeGeometry(2.5, 8.2, 24, 1, true), spotlightMat);
      cone.position.set(sx, 4.45, -5.0);
      cone.rotation.z = sx * -0.05;
      scene.add(cone);

      const pool = new THREE.Mesh(new THREE.CircleGeometry(1.85, 28), spotlightMat);
      pool.rotation.x = -Math.PI / 2;
      pool.position.set(sx * 0.92, 0.79, -5.0);
      scene.add(pool);
    });

    // Shared PBR materials for realistic sculpted clinicians & chairs
    const coatMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.48, metalness: 0.04 });
    const chairMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.52, metalness: 0.22 });
    const chairPadMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.65, metalness: 0.1 });
    const chromeMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.22, metalness: 0.88 });
    const pantsMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.7 });
    const shoeMat = new THREE.MeshStandardMaterial({ color: 0x090d16, roughness: 0.45, metalness: 0.15 });
    const glassesMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.25, metalness: 0.8 });
    const shadowMat = new THREE.MeshBasicMaterial({
      map: contactShadowTex,
      transparent: true,
      depthWrite: false,
    });

    const seatEntries: {
      agent: VmdtAgentConfig;
      group: THREE.Group;
      torsoGroup: THREE.Group;
      headGroup: THREE.Group;
      phaseOffset: number;
      ringMat: THREE.MeshBasicMaterial;
      beamMesh: THREE.Mesh;
      beamMat: THREE.MeshBasicMaterial;
      hitbox: THREE.Mesh;
      baseY: number;
    }[] = [];

    const hitboxes: THREE.Mesh[] = [];

    seats.forEach(({ agent, worldPos }, idx) => {
      const seatGroup = new THREE.Group();
      seatGroup.position.copy(worldPos);
      // Face toward the center of the stage (0, y, -5.2)
      seatGroup.lookAt(0, worldPos.y, -5.2);

      const built = buildRealisticClinicianMesh(agent, {
        coatMat,
        chairMat,
        chairPadMat,
        chromeMat,
        pantsMat,
        shoeMat,
        glassesMat,
        shadowMat,
      });
      seatGroup.add(built.group);

      // Floor status ring under chair
      const ringMat = new THREE.MeshBasicMaterial({
        color: STATUS_HEX.idle,
        transparent: true,
        opacity: 0.85,
        side: THREE.DoubleSide,
      });
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.32, 0.41, 28), ringMat);
      ring.rotation.x = -Math.PI / 2;
      ring.position.y = 0.015;
      seatGroup.add(ring);

      // Vertical status beam (visible in live mode)
      const beamMat = new THREE.MeshBasicMaterial({
        color: STATUS_HEX.idle,
        transparent: true,
        opacity: 0,
        side: THREE.DoubleSide,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      });
      const beamMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.4, 2.8, 16, 1, true), beamMat);
      beamMesh.position.y = 1.4;
      seatGroup.add(beamMesh);

      // Invisible raycast hitbox
      const hitbox = new THREE.Mesh(
        new THREE.CylinderGeometry(0.45, 0.45, 1.25, 10),
        new THREE.MeshBasicMaterial({ visible: false })
      );
      hitbox.position.y = 0.6;
      hitbox.userData = { agentId: agent.id, teamId: agent.teamId };
      seatGroup.add(hitbox);
      hitboxes.push(hitbox);

      scene.add(seatGroup);
      seatEntries.push({
        agent,
        group: seatGroup,
        torsoGroup: built.torsoGroup,
        headGroup: built.headGroup,
        phaseOffset: idx * 0.45,
        ringMat,
        beamMesh,
        beamMat,
        hitbox,
        baseY: worldPos.y,
      });
    });

    // Mouse orbital pan, wheel zoom & raycasting (anchored around center point in front of stage & seats)
    const raycaster = new THREE.Raycaster();
    const pointerNdc = new THREE.Vector2(-99, -99);
    const baseOrbitRadius = baseCamPos.z - lookTarget.z;
    const maxAzimuthRad = degToRad(76);
    let targetNormX = 0;
    let targetNormY = 0;
    let targetZoomNorm = 0;
    let currentAzimuth = 0;
    let currentRadius = baseOrbitRadius;

    const clearHoverTimer = () => {
      if (hoverLeaveTimerRef.current !== null) {
        window.clearTimeout(hoverLeaveTimerRef.current);
        hoverLeaveTimerRef.current = null;
      }
    };

    const scheduleHoverClear = (resetPan = false) => {
      if (hoverLeaveTimerRef.current !== null || isPopoverHoveredRef.current) return;
      hoverLeaveTimerRef.current = window.setTimeout(() => {
        hoverLeaveTimerRef.current = null;
        if (!isPopoverHoveredRef.current) {
          setHoveredAgentId(null);
          setHoveredTeam(null);
          if (resetPan && pinnedAgentRef.current === null) {
            targetNormX = 0;
            targetNormY = 0;
          }
        }
      }, 220);
    };

    const handlePointerMove = (e: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      const ny = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      pointerNdc.set(nx, ny);
      if (
        effectivePanModeRef.current === "mouse" &&
        !isPopoverHoveredRef.current &&
        pinnedAgentRef.current === null
      ) {
        targetNormX = nx;
        targetNormY = ny;
      }

      raycaster.setFromCamera(pointerNdc, camera);
      const hits = raycaster.intersectObjects(hitboxes, false);
      if (hits.length > 0) {
        clearHoverTimer();
        const { agentId, teamId } = hits[0].object.userData as { agentId: string; teamId: TeamId };
        setHoveredAgentId(agentId);
        setHoveredTeam(teamId);
        renderer.domElement.style.cursor = "pointer";
      } else {
        const wedgeHits = raycaster.intersectObjects(wedgeMeshes, false);
        if (wedgeHits.length > 0) {
          const { teamId } = wedgeHits[0].object.userData as { teamId: TeamId };
          setHoveredTeam(teamId);
          renderer.domElement.style.cursor = "pointer";
        } else {
          renderer.domElement.style.cursor = "default";
        }
        scheduleHoverClear(false);
      }
    };

    const handlePointerClick = (e: MouseEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      const ny = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(new THREE.Vector2(nx, ny), camera);
      const hits = raycaster.intersectObjects(hitboxes, false);
      if (hits.length > 0) {
        clearHoverTimer();
        const { agentId } = hits[0].object.userData as { agentId: string };
        setPinnedAgentId((prev) => (prev === agentId ? null : agentId));
        onSelectAgent?.(agentId);
      } else {
        setPinnedAgentId(null);
        const wedgeHits = raycaster.intersectObjects(wedgeMeshes, false);
        if (wedgeHits.length > 0) {
          const { teamId } = wedgeHits[0].object.userData as { teamId: TeamId };
          frozenPopoverPosRef.current = null;
          setFocusedTeam((prev) => (prev === teamId ? null : teamId));
        }
      }
    };

    const handlePointerLeave = () => {
      if (isPopoverHoveredRef.current || pinnedAgentRef.current !== null) {
        return;
      }
      scheduleHoverClear(true);
    };

    const handleWheel = (e: WheelEvent) => {
      if (effectivePanModeRef.current !== "mouse") return;
      e.preventDefault();
      targetZoomNorm = Math.min(1, Math.max(-1, targetZoomNorm - e.deltaY * 0.0012));
    };

    const handleDoubleClick = () => {
      if (effectivePanModeRef.current === "mouse") {
        targetZoomNorm = 0;
      }
    };

    const domEl = renderer.domElement;
    domEl.addEventListener("pointermove", handlePointerMove);
    domEl.addEventListener("pointerleave", handlePointerLeave);
    domEl.addEventListener("click", handlePointerClick);
    domEl.addEventListener("wheel", handleWheel, { passive: false });
    domEl.addEventListener("dblclick", handleDoubleClick);

    const resizeObserver = new ResizeObserver(() => {
      if (!container) return;
      const w = container.clientWidth || window.innerWidth;
      const h = container.clientHeight || window.innerHeight;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObserver.observe(container);

    let rafId = 0;
    let frameCount = 0;
    const projVec = new THREE.Vector3();
    const currentLook = lookTarget.clone();

    const animate = (timeMs: number) => {
      rafId = requestAnimationFrame(animate);
      const t = timeMs * 0.001;

      // Anchored orbital rotation & zoom (supports click-to-center team division focus)
      if (effectivePanModeRef.current === "slider") {
        targetNormX = sliderPanRef.current.x;
        targetNormY = sliderPanRef.current.y;
        targetZoomNorm = sliderPanRef.current.zoom;
      }
      const curFocusedTeam = focusedTeamRef.current;
      const focusedWedge = curFocusedTeam
        ? wedges.find((w) => w.teamId === curFocusedTeam) ?? null
        : null;

      let desiredAzimuth = targetNormX * maxAzimuthRad;
      let desiredRadius =
        targetZoomNorm >= 0
          ? baseOrbitRadius - targetZoomNorm * (baseOrbitRadius - 9.5)
          : baseOrbitRadius - targetZoomNorm * (24.0 - baseOrbitRadius);
      let desiredCamY = Math.max(4.4, baseCamPos.y + targetNormY * 3.0);
      let desiredLookX = lookTarget.x;
      let desiredLookY = lookTarget.y + targetNormY * 0.35;
      let desiredLookZ = lookTarget.z;

      if (focusedWedge) {
        const teamMidWorld = polarToWorld(focusedWedge.aMid, 7.6, 0.75);
        desiredAzimuth = degToRad(focusedWedge.aMid) * 0.95 + targetNormX * degToRad(4);
        desiredRadius = baseOrbitRadius * 0.8;
        desiredCamY = baseCamPos.y - 0.55 + targetNormY * 0.45;
        desiredLookX = teamMidWorld.x * 0.65;
        desiredLookY = 0.95 + targetNormY * 0.15;
        desiredLookZ = lookTarget.z + (teamMidWorld.z - lookTarget.z) * 0.35;
      }

      currentAzimuth += (desiredAzimuth - currentAzimuth) * 0.08;
      currentRadius += (desiredRadius - currentRadius) * 0.08;
      camera.position.x = Math.sin(currentAzimuth) * currentRadius;
      camera.position.z = desiredLookZ + Math.cos(currentAzimuth) * currentRadius;
      camera.position.y += (desiredCamY - camera.position.y) * 0.08;
      currentLook.x += (desiredLookX - currentLook.x) * 0.08;
      currentLook.y += (desiredLookY - currentLook.y) * 0.08;
      currentLook.z += (desiredLookZ - currentLook.z) * 0.08;
      camera.lookAt(currentLook);

      wedgeEntries.forEach((we) => {
        if (curFocusedTeam && we.teamId === curFocusedTeam) {
          we.mat.emissive.setHex(0x1d4ed8);
          we.mat.emissiveIntensity = 0.22;
        } else {
          we.mat.emissive.setHex(0x000000);
          we.mat.emissiveIntensity = 0;
        }
      });

      // Update seat status rings, beams, and hover lift
      const curMode = modeRef.current;
      const curSpeaker = activeSpeakerRef.current;
      const curStatuses = seatStatusesRef.current;
      const curHovered = hoveredAgentRef.current;
      const curPinned = pinnedAgentRef.current;

      seatEntries.forEach((entry) => {
        const rawStatus: AgentSeatStatus =
          curMode === "hall"
            ? "idle"
            : curSpeaker === entry.agent.id
              ? "running"
              : curStatuses[entry.agent.id] || "queued";

        entry.ringMat.color.setHex(STATUS_HEX[rawStatus]);
        const isHighlighted =
          curHovered === entry.agent.id ||
          curPinned === entry.agent.id ||
          selectedAgentRef.current === entry.agent.id;
        const isSpeaker = curMode === "live" && rawStatus === "running";

        const targetY = entry.baseY + (isHighlighted ? 0.22 : isSpeaker ? Math.sin(t * 4) * 0.05 + 0.08 : 0);
        entry.group.position.y += (targetY - entry.group.position.y) * 0.14;

        const isDimmedByFocus = Boolean(curFocusedTeam && entry.agent.teamId !== curFocusedTeam && !isHighlighted);
        const targetScale = isHighlighted ? 1.02 : isDimmedByFocus ? 0.78 : isSpeaker ? 0.92 : 0.84;
        entry.group.scale.lerp(new THREE.Vector3(targetScale, targetScale, targetScale), 0.14);

        // Subtle realistic idle breathing & gentle head micro-turns
        const p = t + entry.phaseOffset;
        entry.torsoGroup.scale.y = 1 + Math.sin(p * 1.6) * 0.014;
        entry.headGroup.rotation.y = Math.sin(p * 0.55) * (isSpeaker ? 0.14 : 0.06);
        entry.headGroup.rotation.x = Math.cos(p * 0.7) * 0.025;

        const dimFactor = isDimmedByFocus ? 0.25 : 1;
        if (curMode === "live") {
          entry.beamMat.color.setHex(isHighlighted ? 0x38bdf8 : STATUS_HEX[rawStatus]);
          entry.beamMat.opacity =
            (isHighlighted
              ? 0.24
              : isSpeaker
                ? 0.24 + Math.sin(t * 5) * 0.08
                : rawStatus === "completed" || rawStatus === "failed"
                  ? 0.12
                  : 0.04) * dimFactor;
        } else {
          entry.beamMat.opacity = (isHighlighted ? 0.22 : 0) * dimFactor;
        }
      });

      renderer.render(scene, camera);

      // Project 3D coordinates to 2D screen positions for HTML labels & popover (every 2 frames)
      frameCount += 1;
      if (frameCount % 2 === 0 || frameCount === 1) {
        const w = container.clientWidth || 1;
        const h = container.clientHeight || 1;

        const nextSeats: Record<string, ScreenPoint> = {};
        seatEntries.forEach((entry) => {
          projVec.copy(entry.group.position);
          projVec.y += 1.25;
          projVec.project(camera);
          nextSeats[entry.agent.id] = {
            x: ((projVec.x + 1) / 2) * w,
            y: ((-projVec.y + 1) / 2) * h,
          };
        });
        setSeatCoords(nextSeats);

        const nextLabels: Record<string, ScreenPoint> = {};
        wedges.forEach((wedge) => {
          projVec.copy(wedge.labelWorldPos);
          projVec.project(camera);
          nextLabels[wedge.teamId] = {
            x: ((projVec.x + 1) / 2) * w,
            y: ((-projVec.y + 1) / 2) * h,
          };
        });
        setLabelCoords(nextLabels);
      }
    };

    rafId = requestAnimationFrame(animate);

    return () => {
      clearHoverTimer();
      cancelAnimationFrame(rafId);
      themeObserver.disconnect();
      resizeObserver.disconnect();
      domEl.removeEventListener("pointermove", handlePointerMove);
      domEl.removeEventListener("pointerleave", handlePointerLeave);
      domEl.removeEventListener("click", handlePointerClick);
      domEl.removeEventListener("wheel", handleWheel);
      domEl.removeEventListener("dblclick", handleDoubleClick);
      pmremGenerator.dispose();
      envTexture.dispose();
      renderer.dispose();
      if (domEl.parentNode === container) {
        container.removeChild(domEl);
      }
    };
  }, [seats, wedges, dividerAngles, onSelectAgent]);

  const activePopoverId = pinnedAgentId ?? hoveredAgentId;
  const activeAgent = activeAgents.find((a) => a.id === activePopoverId) || null;
  const activePoint = activeAgent ? seatCoords[activeAgent.id] : null;

  const containerRect = containerRef.current?.getBoundingClientRect();
  const winW = typeof window !== "undefined" ? window.innerWidth : 1280;
  const winH = typeof window !== "undefined" ? window.innerHeight : 720;
  const absX = activePoint ? (containerRect?.left ?? 0) + activePoint.x : 0;
  const absY = activePoint ? (containerRect?.top ?? 0) + activePoint.y : 0;
  const computedLeft = Math.min(Math.max(absX, 160), winW - 160);
  const computedFlipBelow = absY < 270;
  const computedTop = computedFlipBelow
    ? Math.min(Math.max(absY + 26, 68), winH - 220)
    : Math.min(Math.max(absY - 16, 220), winH - 24);

  let popoverLeft = computedLeft;
  let popoverTop = computedTop;
  let flipBelow = computedFlipBelow;

  if (activeAgent && activePoint) {
    const frozen = frozenPopoverPosRef.current;
    if (
      frozen &&
      frozen.agentId === activeAgent.id &&
      (isPopoverHoveredRef.current || pinnedAgentId === activeAgent.id)
    ) {
      popoverLeft = frozen.left;
      popoverTop = frozen.top;
      flipBelow = frozen.flipBelow;
    } else {
      frozenPopoverPosRef.current = {
        agentId: activeAgent.id,
        left: computedLeft,
        top: computedTop,
        flipBelow: computedFlipBelow,
      };
    }
  } else {
    frozenPopoverPosRef.current = null;
  }

  const popoverNode = (
    <AnimatePresence>
      {activeAgent && activePoint && (
        <motion.div
          key={activeAgent.id}
          initial={{ opacity: 0, y: flipBelow ? -6 : 6, scale: 0.96 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: flipBelow ? -4 : 4, scale: 0.96 }}
          transition={{ duration: 0.14 }}
          style={{
            left: `${popoverLeft}px`,
            top: `${popoverTop}px`,
          }}
          onPointerMove={(e) => e.stopPropagation()}
          onMouseEnter={() => {
            isPopoverHoveredRef.current = true;
            if (hoverLeaveTimerRef.current !== null) {
              window.clearTimeout(hoverLeaveTimerRef.current);
              hoverLeaveTimerRef.current = null;
            }
          }}
          onMouseLeave={() => {
            isPopoverHoveredRef.current = false;
            if (hoverLeaveTimerRef.current !== null) {
              window.clearTimeout(hoverLeaveTimerRef.current);
            }
            hoverLeaveTimerRef.current = window.setTimeout(() => {
              hoverLeaveTimerRef.current = null;
              if (!isPopoverHoveredRef.current) {
                setHoveredAgentId(null);
                setHoveredTeam(null);
              }
            }, 220);
          }}
          onClick={(e) => e.stopPropagation()}
          className={`pointer-events-auto fixed z-[9999] w-[300px] -translate-x-1/2 ${
            flipBelow ? "" : "-translate-y-full"
          } rounded-xl border border-slate-200/95 bg-white/95 p-3 shadow-2xl backdrop-blur-md dark:border-sky-400/35 dark:bg-slate-900/95 dark:shadow-[0_12px_40px_rgba(2,6,23,0.9)]`}
        >
          <div className="flex items-start justify-between gap-2.5">
            <div className="flex items-center gap-2.5">
              <div className="h-10 w-10 shrink-0 rounded-lg bg-slate-100 p-0.5 dark:bg-slate-800">
                <DoctorAvatar
                  variant={activeAgent.avatarVariant}
                  scrubColor={activeAgent.scrubColor}
                  hasGlasses={activeAgent.hasGlasses}
                  propType={activeAgent.propType}
                  size={36}
                />
              </div>
              <div>
                <p className="text-xs font-bold leading-tight text-slate-900 dark:text-slate-50">
                  {activeAgent.displayName}
                </p>
                <p className="text-[11px] font-medium text-blue-600 dark:text-sky-400">
                  {activeAgent.specialty}
                </p>
              </div>
            </div>
            {pinnedAgentId === activeAgent.id && (
              <button
                type="button"
                aria-label="Close agent card"
                onClick={() => setPinnedAgentId(null)}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="mt-2 rounded-lg bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-600 dark:bg-slate-800/75 dark:text-slate-300">
            <p className="line-clamp-3 leading-snug">
              <span className="font-semibold text-slate-700 dark:text-slate-200">Stance: </span>
              {activeAgent.personalitySummary}
            </p>
          </div>

          {mode === "live" && (
            <div className="mt-2 space-y-2 border-t border-slate-200/70 pt-2 dark:border-slate-700/70">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-slate-500 dark:text-slate-400">Live Status</span>
                <div className="flex items-center gap-1.5">
                  {seatRedFlags[activeAgent.id]?.stanceStatus && (
                    <span className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      {seatRedFlags[activeAgent.id].stanceStatus}
                    </span>
                  )}
                  <span className="inline-flex items-center gap-1 font-semibold capitalize text-slate-800 dark:text-slate-100">
                    {(activeSpeakerId === activeAgent.id ||
                      seatStatuses[activeAgent.id] === "running") && (
                      <Sparkles className="h-3 w-3 text-sky-400" />
                    )}
                    {seatStatuses[activeAgent.id] === "failed" && (
                      <AlertCircle className="h-3 w-3 text-rose-500" />
                    )}
                    {activeSpeakerId === activeAgent.id
                      ? "active speaker"
                      : STATUS_LABEL[seatStatuses[activeAgent.id] || "queued"]}
                  </span>
                </div>
              </div>
              {seatStatuses[activeAgent.id] === "failed" && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-2 py-1 text-[10px] leading-snug text-rose-700 dark:text-rose-300">
                  <span className="font-bold">Failure Reason: </span>
                  <span className="line-clamp-2">
                    {seatErrors[activeAgent.id] || "Agent execution failed. Click Retry to re-run."}
                  </span>
                </div>
              )}
              {seatRedFlags[activeAgent.id]?.redFlag && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/12 px-2 py-1 text-[10px] font-medium text-rose-700 dark:text-rose-300">
                  <span className="font-bold uppercase">Red Flag: </span>
                  {seatRedFlags[activeAgent.id].reason || "Safety or evidence concern flagged for Chair audit."}
                </div>
              )}
              {seatConclusions[activeAgent.id] && (
                <p className="line-clamp-2 text-[11px] leading-snug text-slate-600 dark:text-slate-300">
                  {seatConclusions[activeAgent.id]}
                </p>
              )}
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={!isSimulationRunning}
                  onClick={() => onRunFirst?.(activeAgent.id)}
                  className="inline-flex flex-1 items-center justify-center gap-1 rounded-md bg-emerald-500/15 px-2 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-500/25 disabled:opacity-45 dark:text-emerald-300"
                >
                  <Play className="h-3 w-3" />
                  Run First
                </button>
                <button
                  type="button"
                  onClick={() => onRetryAgent?.(activeAgent.id)}
                  className="inline-flex flex-1 items-center justify-center gap-1 rounded-md bg-blue-500/15 px-2 py-1 text-[11px] font-semibold text-blue-700 hover:bg-blue-500/25 dark:text-sky-300"
                >
                  <RotateCcw className="h-3 w-3" />
                  Retry
                </button>
                <button
                  type="button"
                  onClick={() => onPauseAgent?.(activeAgent.id)}
                  className="inline-flex flex-1 items-center justify-center gap-1 rounded-md bg-slate-500/15 px-2 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-500/25 dark:text-slate-300"
                >
                  <Pause className="h-3 w-3" />
                  Pause
                </button>
              </div>
            </div>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );

  return (
    <div className="relative h-full w-full overflow-hidden select-none isolate">
      {/* Three.js WebGL Canvas Mount */}
      <div ref={containerRef} className="absolute inset-0 h-full w-full" />

      {webglError && (
        <div className="absolute inset-0 flex items-center justify-center bg-slate-900/80 text-sm text-slate-200">
          3D WebGL view is unavailable in this browser context.
        </div>
      )}

      {/* Hovered Seat Role-ID Badge */}
      {hoveredAgentId && seatCoords[hoveredAgentId] && (
        <div
          style={{
            left: `${seatCoords[hoveredAgentId].x}px`,
            top: `${seatCoords[hoveredAgentId].y + 18}px`,
            transform: "translate(-50%, 0)",
          }}
          className="pointer-events-none absolute z-20 rounded-full border border-sky-400/50 bg-slate-900/90 px-2 py-0.5 text-[10px] font-bold tracking-wide text-sky-300 shadow-md"
        >
          {hoveredAgentId}
        </div>
      )}

      {/* 3D-Projected Specialty Team Labels Along Outer Auditorium Rim */}
      {wedges.map((w) => {
        const pt = labelCoords[w.teamId];
        if (!pt) return null;
        const isHot = hoveredTeam === w.teamId || focusedTeam === w.teamId;
        const rot = -w.aMid * 0.28;
        return (
          <button
            key={w.teamId}
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              frozenPopoverPosRef.current = null;
              setFocusedTeam((prev) => (prev === w.teamId ? null : w.teamId));
            }}
            style={{
              left: `${pt.x}px`,
              top: `${pt.y}px`,
              transform: `translate(-50%, -50%) rotate(${rot}deg)`,
            }}
            title={`Focus ${w.label} division`}
            className={`pointer-events-auto cursor-pointer absolute z-20 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[10px] font-semibold tracking-wide transition-colors duration-200 sm:text-[11px] ${
              focusedTeam === w.teamId
                ? "bg-blue-600 text-white shadow-md dark:bg-sky-500"
                : isHot
                  ? "bg-blue-600/20 text-blue-700 dark:bg-sky-400/25 dark:text-sky-200 shadow-sm"
                  : "text-slate-700/90 hover:bg-slate-200/60 dark:text-indigo-200/85 dark:hover:bg-slate-800/60"
            }`}
          >
            {w.label}
          </button>
        );
      })}

      {/* Compact Single-Row 6-Team Division Focus Bar */}
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          bottom:
            effectivePanMode === "slider" && sliderControlsOpen
              ? "calc(max(0.55rem, env(safe-area-inset-bottom)) + 3.25rem)"
              : "max(0.55rem, env(safe-area-inset-bottom))",
        }}
        className="pointer-events-auto absolute left-1/2 z-30 flex max-w-[96vw] -translate-x-1/2 flex-col items-center gap-1.5"
      >
        {focusedTeam && (
          <div className="inline-flex items-center gap-2 rounded-full border border-sky-400/40 bg-slate-900/90 px-3 py-0.5 text-[11px] font-semibold text-sky-200 shadow-lg backdrop-blur-md">
            <span>Viewing: {TEAM_DEFINITIONS[focusedTeam].label}</span>
            <button
              type="button"
              onClick={() => {
                frozenPopoverPosRef.current = null;
                setFocusedTeam(null);
              }}
              className="rounded-full bg-sky-500/25 px-2 py-0.5 text-[10px] font-bold text-sky-100 hover:bg-sky-500/40"
            >
              Reset View (Esc)
            </button>
          </div>
        )}
        <div className="flex max-w-full flex-nowrap items-center gap-1 overflow-x-auto rounded-full border border-slate-200/90 bg-white/85 px-2 py-1 shadow-lg backdrop-blur-md dark:border-sky-400/25 dark:bg-slate-900/85">
          <button
            type="button"
            onClick={() => {
              frozenPopoverPosRef.current = null;
              setFocusedTeam(null);
            }}
            className={`shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-semibold transition sm:px-2.5 sm:text-[11px] ${
              focusedTeam === null
                ? "bg-blue-600 text-white shadow-sm dark:bg-sky-500"
                : "text-slate-600 hover:bg-slate-200/70 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            All Teams
          </button>
          {DEFAULT_TEAMS.map((tId) => {
            const isSel = focusedTeam === tId;
            return (
              <button
                key={tId}
                type="button"
                onClick={() => {
                  frozenPopoverPosRef.current = null;
                  setFocusedTeam((prev) => (prev === tId ? null : tId));
                }}
                className={`shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-semibold transition sm:px-2.5 sm:text-[11px] ${
                  isSel
                    ? "bg-blue-600 text-white shadow-sm dark:bg-sky-500"
                    : "text-slate-600 hover:bg-slate-200/70 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                {TEAM_DEFINITIONS[tId].shortLabel}
              </button>
            );
          })}
          {effectivePanMode === "slider" && (
            <button
              type="button"
              onClick={() => setSliderControlsOpen((v) => !v)}
              className={`shrink-0 whitespace-nowrap rounded-full border px-2 py-0.5 text-[10px] font-semibold transition sm:px-2.5 sm:text-[11px] ${
                sliderControlsOpen
                  ? "border-sky-400 bg-sky-500/20 text-sky-700 dark:text-sky-200"
                  : "border-slate-300/80 text-slate-600 hover:bg-slate-200/70 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              Camera Controls
            </button>
          )}
        </div>
      </div>

      {/* Collapsible Floating Camera Pan Sliders (Active when expanded in Slider/Touch Mode) */}
      {effectivePanMode === "slider" && sliderControlsOpen && (
        <div
          onClick={(e) => e.stopPropagation()}
          style={{ bottom: "max(1rem, env(safe-area-inset-bottom))" }}
          className="pointer-events-auto absolute bottom-4 left-1/2 z-30 flex -translate-x-1/2 flex-wrap items-center gap-3 rounded-2xl border border-slate-200/90 bg-white/85 px-3.5 py-2 text-[11px] shadow-lg backdrop-blur-md dark:border-sky-400/25 dark:bg-slate-900/85"
        >
          <label className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-200">
            <span>Pan</span>
            <input
              type="range"
              aria-label="Horizontal camera pan"
              min={-1}
              max={1}
              step={0.02}
              value={sliderPan.x}
              onChange={(e) => setSliderPan((p) => ({ ...p, x: Number(e.target.value) }))}
              className="w-24 accent-blue-600 dark:accent-sky-400 sm:w-32"
            />
          </label>
          <label className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-200">
            <span>Tilt</span>
            <input
              type="range"
              aria-label="Vertical camera tilt"
              min={-1}
              max={1}
              step={0.02}
              value={sliderPan.y}
              onChange={(e) => setSliderPan((p) => ({ ...p, y: Number(e.target.value) }))}
              className="w-20 accent-blue-600 dark:accent-sky-400 sm:w-24"
            />
          </label>
          <label className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-200">
            <span>Zoom</span>
            <input
              type="range"
              aria-label="Camera zoom"
              min={-1}
              max={1}
              step={0.02}
              value={sliderPan.zoom}
              onChange={(e) => setSliderPan((p) => ({ ...p, zoom: Number(e.target.value) }))}
              className="w-20 accent-blue-600 dark:accent-sky-400 sm:w-24"
            />
          </label>
          {(sliderPan.x !== 0 || sliderPan.y !== 0 || sliderPan.zoom !== 0) && (
            <button
              type="button"
              onClick={() => setSliderPan({ x: 0, y: 0, zoom: 0 })}
              className="inline-flex items-center gap-1 rounded-lg bg-slate-200/80 px-2 py-1 text-[10px] font-semibold text-slate-700 hover:bg-slate-300/80 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              <RotateCcw className="h-3 w-3" />
              Center
            </button>
          )}
        </div>
      )}

      {/* Floating Glassmorphic Agent Popover Portaled to document.body at z-[9999] */}
      {typeof document !== "undefined" ? createPortal(popoverNode, document.body) : popoverNode}
    </div>
  );
};

export default Auditorium3D;
