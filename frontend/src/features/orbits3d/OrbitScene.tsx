/**
 * 3D orbit scene (Three.js) (F-14). Frame: TEME/ECI with z = north, 1 unit = 1 Earth radius;
 * the Earth (lat/lon grid) is rotated by Greenwich sidereal time so ground positions line
 * up. Satellites are points coloured by role; the selected conjunction pair is joined by a
 * line and drawn with orbit paths; maneuvering satellites (from a P1 solution) are green.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import { earthRotation, orbitPath, positionsAt, type Sat } from "./propagation";

export const ROLE_COLORS = {
  background: "#94a3b8",
  conjunction: "#fb923c",
  maneuver: "#22c55e",
  selected: "#ef4444",
};

export interface OrbitSceneProps {
  sats: Sat[];
  time: Date;
  /** NORAD ids involved in screened conjunctions. */
  conjunctionIds?: ReadonlySet<number>;
  /** NORAD ids chosen to maneuver by a solution. */
  maneuverIds?: ReadonlySet<number>;
  /** The selected event's pair. */
  selectedPair?: [number, number] | null;
  onCanvas?: (canvas: HTMLCanvasElement | null) => void;
  height?: number;
}

interface SceneState {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  frame: THREE.Group;
  earth: THREE.Group;
  points: THREE.Points;
  overlay: THREE.Group;
}

function buildEarth(): THREE.Group {
  const earth = new THREE.Group();
  const globe = new THREE.Mesh(
    new THREE.SphereGeometry(1, 64, 48),
    new THREE.MeshPhongMaterial({ color: 0x1e3a8a, emissive: 0x0b1530, shininess: 12 }),
  );
  // Sphere geometry has its poles on Y; our frame has the pole on Z.
  globe.rotation.x = Math.PI / 2;
  earth.add(globe);

  const grid: number[] = [];
  const r = 1.002;
  const seg = 96;
  for (let lat = -60; lat <= 60; lat += 30) {
    const phi = (lat * Math.PI) / 180;
    for (let i = 0; i < seg; i++) {
      for (const k of [i, i + 1]) {
        const lam = (2 * Math.PI * k) / seg;
        grid.push(r * Math.cos(phi) * Math.cos(lam), r * Math.cos(phi) * Math.sin(lam), r * Math.sin(phi));
      }
    }
  }
  for (let lon = 0; lon < 360; lon += 30) {
    const lam = (lon * Math.PI) / 180;
    for (let i = 0; i < seg / 2; i++) {
      for (const k of [i, i + 1]) {
        const phi = -Math.PI / 2 + (Math.PI * k) / (seg / 2);
        grid.push(r * Math.cos(phi) * Math.cos(lam), r * Math.cos(phi) * Math.sin(lam), r * Math.sin(phi));
      }
    }
  }
  const lines = new THREE.LineSegments(
    new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(grid, 3)),
    new THREE.LineBasicMaterial({ color: 0x60a5fa, transparent: true, opacity: 0.35 }),
  );
  earth.add(lines);
  // Prime meridian marker so Earth rotation is visible.
  const pm = new THREE.Mesh(new THREE.SphereGeometry(0.015, 8, 8), new THREE.MeshBasicMaterial({ color: 0xfacc15 }));
  pm.position.set(1.005, 0, 0);
  earth.add(pm);
  return earth;
}

function webglAvailable(): boolean {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(window.WebGLRenderingContext && (canvas.getContext("webgl2") || canvas.getContext("webgl")));
  } catch {
    return false;
  }
}

export function OrbitScene({ sats, time, conjunctionIds, maneuverIds, selectedPair, onCanvas, height = 520 }: OrbitSceneProps) {
  const mountRef = useRef<HTMLDivElement>(null);
  const stateRef = useRef<SceneState | null>(null);
  const [supported] = useState(webglAvailable);
  const onCanvasRef = useRef(onCanvas);
  useEffect(() => {
    onCanvasRef.current = onCanvas;
  }, [onCanvas]);

  // ---------------------------------------------------------------- setup / teardown
  useEffect(() => {
    const mount = mountRef.current;
    if (!mount || !supported) return;
    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    mount.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.add(new THREE.AmbientLight(0xffffff, 0.6));
    const sun = new THREE.DirectionalLight(0xffffff, 1.2);
    sun.position.set(5, 3, 5);
    scene.add(sun);

    const camera = new THREE.PerspectiveCamera(45, 1, 0.01, 1000);
    camera.position.set(0, 1.6, 4.2);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.minDistance = 1.2;
    controls.maxDistance = 30;

    const frame = new THREE.Group();
    frame.rotation.x = -Math.PI / 2; // ECI z (north) → screen up
    scene.add(frame);
    const earth = buildEarth();
    frame.add(earth);

    const points = new THREE.Points(
      new THREE.BufferGeometry(),
      new THREE.PointsMaterial({ size: 0.035, vertexColors: true, sizeAttenuation: true }),
    );
    frame.add(points);
    const overlay = new THREE.Group();
    frame.add(overlay);

    const resize = () => {
      const w = mount.clientWidth || 600;
      const h = mount.clientHeight || height;
      renderer.setSize(w, h, false);
      renderer.domElement.style.width = "100%";
      renderer.domElement.style.height = "100%";
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    resize();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    ro?.observe(mount);

    renderer.setAnimationLoop(() => {
      controls.update();
      renderer.render(scene, camera);
    });
    stateRef.current = { renderer, scene, camera, controls, frame, earth, points, overlay };
    onCanvasRef.current?.(renderer.domElement);

    return () => {
      onCanvasRef.current?.(null);
      ro?.disconnect();
      renderer.setAnimationLoop(null);
      controls.dispose();
      scene.traverse((obj) => {
        const o = obj as THREE.Mesh;
        o.geometry?.dispose();
        const mat = o.material as THREE.Material | THREE.Material[] | undefined;
        (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((m) => m.dispose());
      });
      renderer.dispose();
      renderer.domElement.remove();
      stateRef.current = null;
    };
  }, [supported, height]);

  // ---------------------------------------------------------------- colours per role
  const colors = useMemo(() => {
    const arr = new Float32Array(sats.length * 3);
    const c = new THREE.Color();
    sats.forEach((s, i) => {
      const role = selectedPair?.includes(s.norad_id)
        ? ROLE_COLORS.selected
        : maneuverIds?.has(s.norad_id)
          ? ROLE_COLORS.maneuver
          : conjunctionIds?.has(s.norad_id)
            ? ROLE_COLORS.conjunction
            : ROLE_COLORS.background;
      c.set(role);
      arr.set([c.r, c.g, c.b], 3 * i);
    });
    return arr;
  }, [sats, conjunctionIds, maneuverIds, selectedPair]);

  // ---------------------------------------------------------------- per-time update
  useEffect(() => {
    const st = stateRef.current;
    if (!st) return;
    st.earth.rotation.z = earthRotation(time);

    const positions = positionsAt(sats, time);
    const geom = st.points.geometry;
    geom.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geom.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    geom.computeBoundingSphere();

    // Overlay: selected pair line + orbit paths for the pair and maneuvering sats.
    st.overlay.children.forEach((child) => {
      const o = child as THREE.Line;
      o.geometry.dispose();
      (o.material as THREE.Material).dispose();
    });
    st.overlay.clear();
    const byId = new Map(sats.map((s, i) => [s.norad_id, i]));
    const pathFor = (sat: Sat, color: string, opacity: number) => {
      const pts = orbitPath(sat, time).map(([x, y, z]) => new THREE.Vector3(x, y, z));
      if (pts.length < 2) return;
      st.overlay.add(
        new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, transparent: true, opacity })),
      );
    };
    if (selectedPair) {
      const [a, b] = selectedPair.map((id) => byId.get(id));
      if (a !== undefined && b !== undefined) {
        const pa = new THREE.Vector3(positions[3 * a], positions[3 * a + 1], positions[3 * a + 2]);
        const pb = new THREE.Vector3(positions[3 * b], positions[3 * b + 1], positions[3 * b + 2]);
        if ([pa, pb].every((p) => Number.isFinite(p.x))) {
          st.overlay.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([pa, pb]), new THREE.LineBasicMaterial({ color: ROLE_COLORS.selected })));
          for (const p of [pa, pb]) {
            const marker = new THREE.Mesh(new THREE.SphereGeometry(0.025, 12, 12), new THREE.MeshBasicMaterial({ color: ROLE_COLORS.selected }));
            marker.position.copy(p);
            st.overlay.add(marker);
          }
        }
        pathFor(sats[a]!, ROLE_COLORS.selected, 0.7);
        pathFor(sats[b]!, "#f97316", 0.7);
      }
    }
    if (maneuverIds) {
      let n = 0;
      for (const id of maneuverIds) {
        const i = byId.get(id);
        if (i === undefined || selectedPair?.includes(id)) continue;
        if (n++ >= 20) break; // keep the scene readable
        pathFor(sats[i]!, ROLE_COLORS.maneuver, 0.35);
      }
    }
  }, [sats, time, colors, maneuverIds, selectedPair]);

  if (!supported) {
    return (
      <div className="bg-muted/40 text-muted-foreground flex items-center justify-center rounded-lg border text-sm" style={{ height }} data-testid="orbit-scene-fallback">
        WebGL is not available in this browser, so the 3D view is disabled. The event list and time controls still work.
      </div>
    );
  }
  return <div ref={mountRef} className="relative w-full overflow-hidden rounded-lg bg-slate-950" style={{ height }} data-testid="orbit-scene" />;
}

export function SceneLegend() {
  return (
    <div className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {(
        [
          ["background", "other objects"],
          ["conjunction", "in a screened conjunction"],
          ["maneuver", "maneuver chosen by solution"],
          ["selected", "selected event pair"],
        ] as const
      ).map(([role, label]) => (
        <span key={role} className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-full" style={{ background: ROLE_COLORS[role] }} />
          {label}
        </span>
      ))}
      <span>drag to rotate · scroll to zoom · yellow dot = prime meridian</span>
    </div>
  );
}
