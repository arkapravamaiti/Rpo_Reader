import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { CSS2DObject, CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";
import { Maximize2, RotateCcw } from "lucide-react";
import {
  GROUP_DEFS,
  buildGroupSummaryLinks,
  type DiagramItem,
  type DiagramSceneData,
  type GroupId,
} from "../../utils/diagramModel";

interface Diagram3DCanvasProps {
  scene: DiagramSceneData;
  selectedId: string | null;
  onSelectItem: (item: DiagramItem) => void;
  onSelectGroup?: (groupId: GroupId) => void;
  onFallbackTo2D?: () => void;
}

/**
 * Calm, light-mode Three.js frosted-glass tile view:
 * - Rounded glass tiles standing on one pastel platform per group
 * - Layered left-to-right / top-to-bottom following data flow
 * - HemisphereLight + gentle soft shadows, light lavender background
 * - NO starfield, NO dark fog, NO auto-rotation
 * - Sharp HTML labels via CSS2DRenderer (colliding labels hidden)
 * - Group-to-group arcs by default; node edges only on hover or selection
 * - Fixed 3/4 camera angle with smooth 600ms fly-to easing on selection
 */
export function Diagram3DCanvas({
  scene,
  selectedId,
  onSelectItem,
  onSelectGroup,
  onFallbackTo2D,
}: Diagram3DCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const camRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const defaultPoseRef = useRef<{ pos: THREE.Vector3; target: THREE.Vector3 }>({
    pos: new THREE.Vector3(0, 14, 22),
    target: new THREE.Vector3(0, 0.5, 0),
  });
  const animRef = useRef<{
    startPos: THREE.Vector3;
    endPos: THREE.Vector3;
    startTarget: THREE.Vector3;
    endTarget: THREE.Vector3;
    startTime: number;
    duration: number;
  } | null>(null);

  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [webglError, setWebglError] = useState<string | null>(null);

  const flyTo = (endPos: THREE.Vector3, endTarget: THREE.Vector3, duration = 600) => {
    const cam = camRef.current;
    const ctrl = controlsRef.current;
    if (!cam || !ctrl) return;
    animRef.current = {
      startPos: cam.position.clone(),
      endPos,
      startTarget: ctrl.target.clone(),
      endTarget,
      startTime: performance.now(),
      duration,
    };
  };

  const handleReset = () => {
    flyTo(defaultPoseRef.current.pos.clone(), defaultPoseRef.current.target.clone(), 550);
  };

  useEffect(() => {
    const container = containerRef.current;
    if (!container || scene.items.length === 0) return;

    const width = container.clientWidth || 960;
    const height = container.clientHeight || 480;
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: "high-performance" });
    } catch {
      setWebglError("WebGL unavailable — switched to 2D view.");
      onFallbackTo2D?.();
      return;
    }

    setWebglError(null);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.setClearColor(0xf3eafd, 1);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.02;

    const labelRenderer = new CSS2DRenderer();
    labelRenderer.setSize(width, height);
    labelRenderer.domElement.style.position = "absolute";
    labelRenderer.domElement.style.inset = "0";
    labelRenderer.domElement.style.pointerEvents = "none";

    container.innerHTML = "";
    container.appendChild(renderer.domElement);
    container.appendChild(labelRenderer.domElement);

    const threeScene = new THREE.Scene();
    threeScene.background = new THREE.Color(0xf3eafd);

    const camera = new THREE.PerspectiveCamera(36, width / height, 0.1, 180);
    camRef.current = camera;

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.autoRotate = false;
    controls.minPolarAngle = Math.PI * 0.2;
    controls.maxPolarAngle = Math.PI * 0.44;
    controls.minDistance = 8;
    controls.maxDistance = 58;
    controlsRef.current = controls;

    // Soft daylight hemisphere + gentle directional shadow light (zero harsh neon!)
    const hemi = new THREE.HemisphereLight(0xffffff, 0xd8c8f2, 1.55);
    threeScene.add(hemi);

    const sun = new THREE.DirectionalLight(0xffffff, 0.85);
    sun.position.set(12, 22, 16);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    sun.shadow.radius = 6;
    sun.shadow.camera.near = 2;
    sun.shadow.camera.far = 65;
    const sc = 22;
    sun.shadow.camera.left = -sc;
    sun.shadow.camera.right = sc;
    sun.shadow.camera.top = sc;
    sun.shadow.camera.bottom = -sc;
    threeScene.add(sun);

    // Subtle ground receiver for contact shadows
    const floorGeo = new THREE.PlaneGeometry(90, 90);
    const floorMat = new THREE.ShadowMaterial({ opacity: 0.08 });
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.02;
    floor.receiveShadow = true;
    threeScene.add(floor);

    // Rounded rectangle helper for pastel platforms & upright glass tiles
    const makeRoundedRectGeo = (w: number, h: number, r: number, depth: number) => {
      const s = new THREE.Shape();
      const x = -w / 2;
      const y = -h / 2;
      s.moveTo(x + r, y);
      s.lineTo(x + w - r, y);
      s.quadraticCurveTo(x + w, y, x + w, y + r);
      s.lineTo(x + w, y + h - r);
      s.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
      s.lineTo(x + r, y + h);
      s.quadraticCurveTo(x, y + h, x, y + h - r);
      s.lineTo(x, y + r);
      s.quadraticCurveTo(x, y, x + r, y);
      const geo = new THREE.ExtrudeGeometry(s, {
        depth,
        bevelEnabled: true,
        bevelThickness: 0.08,
        bevelSize: 0.08,
        bevelSegments: 3,
      });
      geo.center();
      return geo;
    };

    // Place platforms in data-flow layers (top=control, mid=automation+inspection, bottom=integrations)
    const platformPositions: Record<GroupId, THREE.Vector3> = {
      control: new THREE.Vector3(0, 0.16, -6.5),
      automation: new THREE.Vector3(-6.2, 0.16, 0.5),
      inspection: new THREE.Vector3(6.2, 0.16, 0.5),
      integrations: new THREE.Vector3(0, 0.16, 7.2),
    };

    const disposable: { dispose: () => void }[] = [floorGeo, floorMat];
    const tileMeshes: THREE.Mesh[] = [];
    const tilePosMap = new Map<string, THREE.Vector3>();
    const groupCenterMap = new Map<GroupId, THREE.Vector3>();
    const labelObjs: { obj: CSS2DObject; worldPos: THREE.Vector3; priority: number }[] = [];

    const activeFocusId = hoveredId ?? selectedId;
    const focusConnected = new Set<string>();
    if (activeFocusId) {
      focusConnected.add(activeFocusId);
      for (const l of scene.links) {
        if (l.sourceId === activeFocusId || l.targetId === activeFocusId) {
          focusConnected.add(l.sourceId);
          focusConnected.add(l.targetId);
        }
      }
    }

    const bbox = new THREE.Box3();
    scene.groups.forEach((g) => {
      const items = scene.items.filter((it) => it.groupId === g.id);
      if (items.length === 0) return;

      const cols = Math.min(3, Math.max(1, items.length));
      const rows = Math.ceil(items.length / cols);
      const pw = Math.max(5.6, cols * 3.1 + 1.8);
      const pd = Math.max(3.6, rows * 2.5 + 1.4);
      const base = scene.groups.length === 1 ? new THREE.Vector3(0, 0.16, 0) : platformPositions[g.id];
      groupCenterMap.set(g.id, new THREE.Vector3(base.x, 1.0, base.z));

      const platGeo = makeRoundedRectGeo(pw, pd, 0.65, 0.24);
      platGeo.rotateX(Math.PI / 2);
      const platMat = new THREE.MeshPhysicalMaterial({
        color: g.hexFill,
        roughness: 0.52,
        metalness: 0.02,
        clearcoat: 0.25,
      });
      const plat = new THREE.Mesh(platGeo, platMat);
      plat.position.copy(base);
      plat.receiveShadow = true;
      plat.castShadow = true;
      plat.userData = { groupId: g.id };
      threeScene.add(plat);
      disposable.push(platGeo, platMat);
      bbox.expandByObject(plat);

      // Place platform label cleanly along the front lip so upright tiles never overlap it
      const zDiv = document.createElement("div");
      zDiv.className = "dg3d-zone-label";
      zDiv.textContent = g.title;
      zDiv.style.color = g.accent;
      zDiv.style.borderColor = g.border;
      const zLabel = new CSS2DObject(zDiv);
      zLabel.position.set(base.x, 0.36, base.z + pd / 2 + 0.42);
      threeScene.add(zLabel);
      labelObjs.push({
        obj: zLabel,
        worldPos: zLabel.position.clone(),
        priority: 20,
      });

      // Place upright rounded frosted-glass tiles on the platform
      items.forEach((item, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const tx = base.x + (col - (cols - 1) / 2) * 2.95;
        const tz = base.z + (row - (rows - 1) / 2) * 2.35 + 0.25;
        const isSel = item.id === selectedId;
        const isFaded = Boolean(activeFocusId && !focusConnected.has(item.id));
        const th = item.kind === "actor" ? 1.55 : 1.25;
        const tw = item.kind === "more" ? 1.7 : 2.15;

        const tileGeo = makeRoundedRectGeo(tw, th, 0.28, 0.22);
        const tileMat = new THREE.MeshPhysicalMaterial({
          color: isSel ? 0xffffff : 0xffffff,
          emissive: isSel ? 0x7c3aed : g.hexAccent,
          emissiveIntensity: isSel ? 0.2 : 0.04,
          roughness: 0.18,
          metalness: 0.02,
          transmission: 0.22,
          thickness: 0.4,
          clearcoat: 0.9,
          clearcoatRoughness: 0.12,
          transparent: true,
          opacity: isFaded ? 0.18 : 0.92,
        });
        const tile = new THREE.Mesh(tileGeo, tileMat);
        tile.position.set(tx, th / 2 + 0.34, tz);
        tile.rotation.x = -0.18;
        tile.castShadow = true;
        tile.receiveShadow = true;
        tile.userData = { item };
        threeScene.add(tile);
        tileMeshes.push(tile);
        tilePosMap.set(item.id, tile.position.clone());
        disposable.push(tileGeo, tileMat);

        // Thin colored bottom accent bar on each tile
        const barGeo = new THREE.BoxGeometry(tw - 0.3, 0.09, 0.26);
        const barMat = new THREE.MeshBasicMaterial({
          color: isSel ? 0x7c3aed : g.hexAccent,
          transparent: true,
          opacity: isFaded ? 0.18 : 0.95,
        });
        const bar = new THREE.Mesh(barGeo, barMat);
        bar.position.set(0, -th / 2 + 0.08, 0.01);
        tile.add(bar);
        disposable.push(barGeo, barMat);

        // Crisp CSS2D HTML label
        const div = document.createElement("div");
        div.className = `dg3d-tile-label ${isSel ? "is-selected" : ""}`;
        div.style.opacity = isFaded ? "0.18" : "1";
        div.style.borderColor = isSel ? "var(--accent)" : g.border;
        div.innerHTML = "";
        const titleEl = document.createElement("strong");
        titleEl.textContent = item.label.length > 16 ? `${item.label.slice(0, 15)}…` : item.label;
        const subEl = document.createElement("span");
        subEl.textContent = item.subtitle.length > 18 ? `${item.subtitle.slice(0, 17)}…` : item.subtitle;
        div.appendChild(titleEl);
        div.appendChild(subEl);

        const lbl = new CSS2DObject(div);
        lbl.position.set(tx, th + 0.62, tz);
        threeScene.add(lbl);
        labelObjs.push({
          obj: lbl,
          worldPos: lbl.position.clone(),
          priority: isSel ? 10 : item.kind === "actor" ? 5 : 1,
        });
      });
    });

    // Show GROUP-TO-GROUP paths by default; node edges ONLY on hover or selection!
    const drawEdge = (a: THREE.Vector3, b: THREE.Vector3, colorHex: number, opacity: number, radius = 0.055) => {
      const mid = new THREE.Vector3().addVectors(a, b).multiplyScalar(0.5);
      mid.y += Math.min(2.8, 1.0 + a.distanceTo(b) * 0.12);
      const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
      const tubeGeo = new THREE.TubeGeometry(curve, 24, radius, 8, false);
      const tubeMat = new THREE.MeshBasicMaterial({ color: colorHex, transparent: true, opacity });
      const tube = new THREE.Mesh(tubeGeo, tubeMat);
      threeScene.add(tube);
      disposable.push(tubeGeo, tubeMat);
    };

    if (activeFocusId) {
      for (const l of scene.links) {
        if (l.sourceId !== activeFocusId && l.targetId !== activeFocusId) continue;
        const a = tilePosMap.get(l.sourceId);
        const b = tilePosMap.get(l.targetId);
        if (a && b) drawEdge(a, b, 0x7c3aed, 0.85, 0.06);
      }
    } else if (scene.groups.length > 1) {
      const gLinks = buildGroupSummaryLinks(scene);
      for (const gl of gLinks) {
        const a = groupCenterMap.get(gl.sourceId as GroupId);
        const b = groupCenterMap.get(gl.targetId as GroupId);
        if (a && b) {
          drawEdge(a, b, GROUP_DEFS[gl.targetId as GroupId].hexAccent, 0.52, 0.07);
        }
      }
    }

    // Fit fixed 3/4 camera angle to scene bounding box
    if (!bbox.isEmpty()) {
      const sphere = new THREE.Sphere();
      bbox.getBoundingSphere(sphere);
      const dist = Math.max(16, sphere.radius * 1.72);
      defaultPoseRef.current = {
        pos: new THREE.Vector3(sphere.center.x + dist * 0.24, sphere.center.y + dist * 0.68, sphere.center.z + dist * 0.9),
        target: sphere.center.clone(),
      };
    }
    camera.position.copy(defaultPoseRef.current.pos);
    controls.target.copy(defaultPoseRef.current.target);
    controls.update();

    // Hide colliding CSS2D labels in screen space
    const updateLabelCollisions = () => {
      const placed: { x: number; y: number; w: number; h: number }[] = [];
      const sorted = [...labelObjs].sort((a, b) => b.priority - a.priority);
      const proj = new THREE.Vector3();
      const cw = renderer.domElement.clientWidth || width;
      const ch = renderer.domElement.clientHeight || height;
      for (const entry of sorted) {
        proj.copy(entry.worldPos).project(camera);
        const sx = (proj.x * 0.5 + 0.5) * cw;
        const sy = (-proj.y * 0.5 + 0.5) * ch;
        const wBox = entry.priority >= 20 ? 148 : 126;
        const hBox = entry.priority >= 20 ? 28 : 42;
        const box = { x: sx - wBox / 2, y: sy - hBox / 2, w: wBox, h: hBox };
        const collides = placed.some(
          (p) => box.x < p.x + p.w && box.x + box.w > p.x && box.y < p.y + p.h && box.y + box.h > p.y,
        );
        const el = entry.obj.element as HTMLElement;
        if (collides && entry.priority < 15) {
          el.style.visibility = "hidden";
        } else {
          el.style.visibility = "visible";
          placed.push(box);
        }
      }
    };

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let downPos = { x: 0, y: 0 };

    const pick = (clientX: number, clientY: number) => {
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(tileMeshes, false);
      return hits.length > 0 ? (hits[0].object.userData.item as DiagramItem) : null;
    };

    const onMove = (e: PointerEvent) => {
      const hit = pick(e.clientX, e.clientY);
      renderer.domElement.style.cursor = hit ? "pointer" : "grab";
      setHoveredId((prev) => (prev === (hit?.id ?? null) ? prev : (hit?.id ?? null)));
    };
    const onDown = (e: PointerEvent) => {
      downPos = { x: e.clientX, y: e.clientY };
      animRef.current = null;
    };
    const onUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y) > 5) return;
      const hit = pick(e.clientX, e.clientY);
      if (hit) {
        onSelectItem(hit);
        const target = tilePosMap.get(hit.id);
        if (target && !prefersReduced) {
          flyTo(
            new THREE.Vector3(target.x + 2.2, target.y + 5.5, target.z + 7.5),
            target.clone(),
            600,
          );
        }
      } else {
        onSelectGroup?.(scene.activeGroupId ?? "control");
      }
    };

    renderer.domElement.addEventListener("pointermove", onMove);
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);

    const ro = new ResizeObserver((entries) => {
      const r = entries[0]?.contentRect;
      if (!r) return;
      camera.aspect = Math.max(1, r.width) / Math.max(1, r.height);
      camera.updateProjectionMatrix();
      renderer.setSize(Math.max(100, r.width), Math.max(100, r.height));
      labelRenderer.setSize(Math.max(100, r.width), Math.max(100, r.height));
    });
    ro.observe(container);

    let hidden = document.hidden;
    const onVis = () => {
      hidden = document.hidden;
    };
    document.addEventListener("visibilitychange", onVis);

    let rafId = 0;
    const animate = () => {
      rafId = requestAnimationFrame(animate);
      if (hidden) return;
      if (animRef.current) {
        const a = animRef.current;
        const p = Math.min(1, (performance.now() - a.startTime) / a.duration);
        const ease = 1 - Math.pow(1 - p, 3);
        camera.position.lerpVectors(a.startPos, a.endPos, ease);
        controls.target.lerpVectors(a.startTarget, a.endTarget, ease);
        if (p >= 1) animRef.current = null;
      }
      controls.update();
      updateLabelCollisions();
      renderer.render(threeScene, camera);
      labelRenderer.render(threeScene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
      document.removeEventListener("visibilitychange", onVis);
      renderer.domElement.removeEventListener("pointermove", onMove);
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      controls.dispose();
      disposable.forEach((d) => d.dispose());
      renderer.dispose();
    };
  }, [scene, selectedId, hoveredId, onSelectItem, onSelectGroup, onFallbackTo2D]);

  if (webglError) {
    return <div className="dg-empty">{webglError}</div>;
  }

  return (
    <div className="dg-3d-wrap">
      <div ref={containerRef} className="dg-3d-canvas" aria-label="3D frosted glass tiles architecture" />
      <div className="dg-controls" role="toolbar" aria-label="3D view controls">
        <button type="button" className="dg-ctrl-btn" onClick={handleReset} title="Reset 3/4 view" aria-label="Reset 3D view">
          <RotateCcw size={14} />
        </button>
        <button type="button" className="dg-ctrl-btn" onClick={handleReset} title="Fit scene" aria-label="Fit 3D scene">
          <Maximize2 size={14} />
        </button>
      </div>
    </div>
  );
}
