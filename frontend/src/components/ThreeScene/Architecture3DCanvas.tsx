import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Maximize2, Pause, Play, RotateCcw, Sparkles } from "lucide-react";
import type { GraphEdge, GraphNode, SerializedGraph } from "../../types/repomind";

interface Architecture3DCanvasProps {
  graph: SerializedGraph | null;
  selectedNodeId: string | null;
  isDarkTheme: boolean;
  height?: number | string;
  compact?: boolean;
  onSelectNode?: (node: GraphNode) => void;
  onDoubleClickNode?: (node: GraphNode) => void;
  onFallbackTo2D?: () => void;
}

const ZONES = [
  { name: "RUN & CONTROL", hex: 0x6b93e8, token: "--zone-blue", pos: new THREE.Vector3(-7.6, 0.2, -5.0) },
  { name: "AUTOMATION", hex: 0xe39e7c, token: "--zone-peach", pos: new THREE.Vector3(7.4, 0.0, -4.4) },
  { name: "INSPECTION", hex: 0x56b593, token: "--zone-green", pos: new THREE.Vector3(-6.8, -0.3, 5.8) },
  { name: "INTEGRATIONS", hex: 0xe07ca5, token: "--zone-pink", pos: new THREE.Vector3(6.8, -0.4, 5.8) },
];

function classifyZone(node: GraphNode): number {
  const path = `${node.file_path ?? ""} ${node.qualified_name ?? ""}`.toLowerCase();
  if (path.includes("test") || path.includes("eval")) return 2;
  if (path.includes("api") || path.includes("route") || path.includes("front") || path.includes("cli")) return 0;
  if (path.includes("storage") || path.includes("db") || path.includes("mcp") || node.node_kind === "external") return 3;
  return 1;
}

function makePillLabel(title: string, sub: string, borderHex: string, isDark: boolean): THREE.Sprite {
  const canvas = document.createElement("canvas");
  canvas.width = 400;
  canvas.height = 104;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.clearRect(0, 0, 400, 104);
    ctx.fillStyle = isDark ? "rgba(27,20,42,0.95)" : "rgba(255,255,255,0.96)";
    ctx.strokeStyle = borderHex;
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.roundRect(6, 6, 388, 92, 20);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = isDark ? "#f5effc" : "#160e24";
    ctx.font = "700 28px Archivo, Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(title.length > 18 ? `${title.slice(0, 17)}…` : title, 200, 40);

    ctx.fillStyle = isDark ? "#c4b5fd" : "#514563";
    ctx.font = "600 18px 'JetBrains Mono', monospace";
    ctx.fillText(sub.length > 22 ? `${sub.slice(0, 21)}…` : sub, 200, 72);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
  tex.needsUpdate = true;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(4.1, 1.06, 1);
  return sprite;
}

export function Architecture3DCanvas({
  graph,
  selectedNodeId,
  isDarkTheme,
  height = "100%",
  compact = false,
  onSelectNode,
  onDoubleClickNode,
  onFallbackTo2D,
}: Architecture3DCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const defaultCamRef = useRef<{ pos: THREE.Vector3; target: THREE.Vector3 }>({
    pos: new THREE.Vector3(0, 16, 26),
    target: new THREE.Vector3(0, 0, 0),
  });
  const camGoalRef = useRef<{ pos: THREE.Vector3; target: THREE.Vector3 } | null>(null);

  const [autoRotate, setAutoRotate] = useState(true);
  const autoRotateRef = useRef(autoRotate);
  autoRotateRef.current = autoRotate;
  const [hovered, setHovered] = useState<{ node: GraphNode; x: number; y: number } | null>(null);
  const [webglError, setWebglError] = useState<string | null>(null);

  // Use instancing for large graphs up to 140 nodes smoothly
  const boundedGraph = useMemo(() => {
    if (!graph || graph.nodes.length === 0) return { nodes: [] as GraphNode[], edges: [] as GraphEdge[] };
    const maxNodes = compact ? 36 : 120;
    if (graph.nodes.length <= maxNodes) return { nodes: graph.nodes, edges: graph.edges };

    const deg = new Map<string, number>();
    for (const e of graph.edges) {
      deg.set(e.source_id, (deg.get(e.source_id) ?? 0) + 1);
      deg.set(e.target_id, (deg.get(e.target_id) ?? 0) + 1);
    }
    const sorted = [...graph.nodes]
      .sort((a, b) => (deg.get(b.id) ?? 0) - (deg.get(a.id) ?? 0) || a.name.localeCompare(b.name))
      .slice(0, maxNodes);
    const keep = new Set(sorted.map((n) => n.id));
    return {
      nodes: sorted,
      edges: graph.edges.filter((e) => keep.has(e.source_id) && keep.has(e.target_id)).slice(0, compact ? 55 : 160),
    };
  }, [graph, compact]);

  const handleReset = () => {
    camGoalRef.current = {
      pos: defaultCamRef.current.pos.clone(),
      target: defaultCamRef.current.target.clone(),
    };
  };

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const width = container.clientWidth || 720;
    const heightPx = container.clientHeight || 460;
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    } catch {
      setWebglError("WebGL is unavailable — falling back to 2D diagram.");
      onFallbackTo2D?.();
      return;
    }

    setWebglError(null);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, heightPx);
    renderer.setClearColor(isDarkTheme ? 0x1b142a : 0xf3eafd, 1);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = isDarkTheme ? 1.12 : 1.04;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, width / heightPx, 0.1, 240);
    cameraRef.current = camera;

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.maxPolarAngle = Math.PI * 0.48;
    controls.minDistance = 8;
    controls.maxDistance = 72;
    controlsRef.current = controls;

    // Bright airy studio lighting for Light Liquid Glass
    scene.add(new THREE.AmbientLight(isDarkTheme ? 0xd8b4fe : 0xffffff, isDarkTheme ? 0.9 : 1.5));
    const key = new THREE.DirectionalLight(0xffffff, isDarkTheme ? 1.4 : 1.8);
    key.position.set(16, 28, 20);
    scene.add(key);
    const rim = new THREE.PointLight(0xa855f7, isDarkTheme ? 28 : 16, 70);
    rim.position.set(-18, 12, -10);
    scene.add(rim);

    // Group nodes into pastel 3D zones
    const buckets: GraphNode[][] = [[], [], [], []];
    for (const n of boundedGraph.nodes) buckets[classifyZone(n)].push(n);

    const positions = new Map<string, THREE.Vector3>();
    const nodeDataList: { node: GraphNode; pos: THREE.Vector3; zoneIdx: number; scale: number; phase: number }[] = [];
    const disposable: { dispose: () => void }[] = [];

    const bbox = new THREE.Box3();
    ZONES.forEach((zone, zIdx) => {
      const items = buckets[zIdx];
      if (items.length === 0) return;

      const padRadius = Math.min(6.4, Math.max(3.0, Math.sqrt(items.length) * 1.95));
      const padGeo = new THREE.CylinderGeometry(padRadius, padRadius, 0.16, 48);
      const padMat = new THREE.MeshPhysicalMaterial({
        color: zone.hex,
        transparent: true,
        opacity: isDarkTheme ? 0.24 : 0.42,
        roughness: 0.3,
        clearcoat: 0.7,
      });
      const pad = new THREE.Mesh(padGeo, padMat);
      pad.position.set(zone.pos.x, -2.0, zone.pos.z);
      scene.add(pad);
      disposable.push(padGeo, padMat);

      const ringGeo = new THREE.TorusGeometry(padRadius, 0.045, 10, 64);
      const ringMat = new THREE.MeshBasicMaterial({
        color: zone.hex,
        transparent: true,
        opacity: isDarkTheme ? 0.65 : 0.72,
      });
      const ring = new THREE.Mesh(ringGeo, ringMat);
      ring.rotation.x = Math.PI / 2;
      ring.position.set(zone.pos.x, -1.9, zone.pos.z);
      scene.add(ring);
      disposable.push(ringGeo, ringMat);

      items.forEach((node, idx) => {
        const angle = idx * 2.39996;
        const r = items.length === 1 ? 0 : Math.min(padRadius - 1.1, 1.35 + Math.sqrt(idx) * 1.45);
        const y = zone.pos.y + ((idx % 3) * 0.85) - 0.15;
        const pos = new THREE.Vector3(
          zone.pos.x + Math.cos(angle) * r,
          y,
          zone.pos.z + Math.sin(angle) * r,
        );
        positions.set(node.id, pos);
        bbox.expandByPoint(pos);
        const isSel = node.id === selectedNodeId;
        nodeDataList.push({
          node,
          pos,
          zoneIdx: zIdx,
          scale: isSel ? 1.38 : node.node_kind === "module" ? 1.08 : 0.86,
          phase: idx * 0.55,
        });
      });
    });

    // InstancedMesh for frosted glass nodes (scales smoothly to 120+ nodes!)
    const nodeGeo = new THREE.SphereGeometry(0.62, 22, 22);
    const nodeMat = new THREE.MeshPhysicalMaterial({
      roughness: 0.16,
      metalness: 0.06,
      clearcoat: 1.0,
      clearcoatRoughness: 0.1,
      transparent: true,
      opacity: 0.94,
    });
    const instanced = new THREE.InstancedMesh(nodeGeo, nodeMat, nodeDataList.length);
    const dummy = new THREE.Object3D();
    const color = new THREE.Color();

    nodeDataList.forEach((item, i) => {
      dummy.position.copy(item.pos);
      dummy.scale.setScalar(item.scale);
      dummy.updateMatrix();
      instanced.setMatrixAt(i, dummy.matrix);
      if (item.node.id === selectedNodeId) {
        color.setHex(0xa855f7);
      } else {
        color.setHex(ZONES[item.zoneIdx].hex);
      }
      instanced.setColorAt(i, color);
    });
    instanced.instanceMatrix.needsUpdate = true;
    if (instanced.instanceColor) instanced.instanceColor.needsUpdate = true;
    scene.add(instanced);
    disposable.push(nodeGeo, nodeMat);

    // Sparse collision-avoided crisp labels (prevents overlap!)
    const placedLabels: THREE.Vector3[] = [];
    const sortedForLabels = [...nodeDataList].sort((a, b) => {
      if (a.node.id === selectedNodeId) return -1;
      if (b.node.id === selectedNodeId) return 1;
      return b.scale - a.scale;
    });
    const maxLabels = compact ? 6 : 8;
    for (const item of sortedForLabels) {
      if (placedLabels.length >= maxLabels) break;
      const tooClose = placedLabels.some((p) => p.distanceTo(item.pos) < 5.6);
      if (tooClose && item.node.id !== selectedNodeId) continue;
      placedLabels.push(item.pos);
      const hexStr = `#${ZONES[item.zoneIdx].hex.toString(16).padStart(6, "0")}`;
      const sprite = makePillLabel(
        item.node.name,
        item.node.file_path ? item.node.file_path.split("/").pop() ?? "" : item.node.node_kind,
        item.node.id === selectedNodeId ? "#a855f7" : hexStr,
        isDarkTheme,
      );
      sprite.position.set(item.pos.x, item.pos.y + 1.25, item.pos.z);
      scene.add(sprite);
      disposable.push(sprite.material, sprite.material.map as THREE.Texture);
    }

    // Curved directional arcs
    const pulseGeo = new THREE.SphereGeometry(0.11, 8, 8);
    const pulses: { curve: THREE.QuadraticBezierCurve3; mesh: THREE.Mesh; speed: number; offset: number }[] = [];
    disposable.push(pulseGeo);

    boundedGraph.edges.forEach((edge, idx) => {
      const a = positions.get(edge.source_id);
      const b = positions.get(edge.target_id);
      if (!a || !b) return;
      const mid = new THREE.Vector3().addVectors(a, b).multiplyScalar(0.5);
      mid.y += Math.min(4.2, 1.2 + a.distanceTo(b) * 0.14);
      const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
      const isActive = edge.source_id === selectedNodeId || edge.target_id === selectedNodeId;
      const lineGeo = new THREE.BufferGeometry().setFromPoints(curve.getPoints(22));
      const lineMat = new THREE.LineBasicMaterial({
        color: isActive ? 0xa855f7 : isDarkTheme ? 0x9f8cc4 : 0x7e6b9c,
        transparent: true,
        opacity: isActive ? 0.92 : isDarkTheme ? 0.34 : 0.42,
      });
      scene.add(new THREE.Line(lineGeo, lineMat));
      disposable.push(lineGeo, lineMat);

      if (!prefersReduced && (pulses.length < (compact ? 16 : 36) || isActive)) {
        const orbMat = new THREE.MeshBasicMaterial({ color: isActive ? 0xa855f7 : 0x7e22ce });
        const orb = new THREE.Mesh(pulseGeo, orbMat);
        scene.add(orb);
        pulses.push({ curve, mesh: orb, speed: 0.18 + (idx % 4) * 0.04, offset: (idx * 0.31) % 1 });
        disposable.push(orbMat);
      }
    });

    // Auto-fit camera to graph bounding sphere with generous margin so disks never clip
    const sphere = new THREE.Sphere();
    if (!bbox.isEmpty()) {
      bbox.getBoundingSphere(sphere);
      const dist = Math.max(22, sphere.radius * 2.55);
      defaultCamRef.current = {
        pos: new THREE.Vector3(sphere.center.x, sphere.center.y + dist * 0.56, sphere.center.z + dist * 0.96),
        target: new THREE.Vector3(sphere.center.x, sphere.center.y - 0.6, sphere.center.z),
      };
    }
    camera.position.copy(defaultCamRef.current.pos);
    controls.target.copy(defaultCamRef.current.target);
    controls.update();

    // Pointer raycasting against InstancedMesh
    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let downPos = { x: 0, y: 0 };

    const pick = (clientX: number, clientY: number) => {
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObject(instanced, false);
      if (hits.length > 0 && hits[0].instanceId != null) {
        return { item: nodeDataList[hits[0].instanceId], rect };
      }
      return null;
    };

    const onMove = (e: PointerEvent) => {
      const hit = pick(e.clientX, e.clientY);
      if (hit) {
        renderer.domElement.style.cursor = "pointer";
        setHovered({ node: hit.item.node, x: e.clientX - hit.rect.left, y: e.clientY - hit.rect.top });
      } else {
        renderer.domElement.style.cursor = "grab";
        setHovered(null);
      }
    };
    const onDown = (e: PointerEvent) => {
      downPos = { x: e.clientX, y: e.clientY };
      camGoalRef.current = null;
    };
    const onUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y) > 5) return;
      const hit = pick(e.clientX, e.clientY);
      if (hit) onSelectNode?.(hit.item.node);
    };
    const onDbl = (e: MouseEvent) => {
      const hit = pick(e.clientX, e.clientY);
      if (hit) onDoubleClickNode?.(hit.item.node);
    };

    renderer.domElement.addEventListener("pointermove", onMove);
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);
    renderer.domElement.addEventListener("dblclick", onDbl);

    const resizeObserver = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (!rect) return;
      camera.aspect = Math.max(1, rect.width) / Math.max(1, rect.height);
      camera.updateProjectionMatrix();
      renderer.setSize(Math.max(100, rect.width), Math.max(100, rect.height));
    });
    resizeObserver.observe(container);

    // Pause rendering automatically when tab is hidden
    let hidden = document.hidden;
    const onVisibility = () => {
      hidden = document.hidden;
    };
    document.addEventListener("visibilitychange", onVisibility);

    const clock = new THREE.Clock();
    let rafId = 0;
    const animate = () => {
      rafId = requestAnimationFrame(animate);
      if (hidden) return;
      const t = clock.getElapsedTime();

      if (camGoalRef.current) {
        camera.position.lerp(camGoalRef.current.pos, 0.12);
        controls.target.lerp(camGoalRef.current.target, 0.12);
        if (camera.position.distanceTo(camGoalRef.current.pos) < 0.08) {
          camGoalRef.current = null;
        }
      }

      controls.autoRotate = !prefersReduced && autoRotateRef.current;
      controls.autoRotateSpeed = 0.45;
      controls.update();

      if (!prefersReduced) {
        for (const p of pulses) {
          p.curve.getPointAt((t * p.speed + p.offset) % 1, p.mesh.position);
        }
      }
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      resizeObserver.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      renderer.domElement.removeEventListener("pointermove", onMove);
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      renderer.domElement.removeEventListener("dblclick", onDbl);
      controls.dispose();
      disposable.forEach((d) => d.dispose());
      renderer.dispose();
    };
  }, [boundedGraph, isDarkTheme, compact, selectedNodeId, onSelectNode, onDoubleClickNode, onFallbackTo2D]);

  if (webglError) {
    return (
      <div className="lg-3d-fallback">
        <Sparkles size={20} />
        <p>{webglError}</p>
      </div>
    );
  }

  if (boundedGraph.nodes.length === 0) {
    return (
      <div className="lg-3d-fallback">
        <Sparkles size={20} />
        <p>No architecture data yet. Click Refresh Analysis to generate the 3D diagram.</p>
      </div>
    );
  }

  return (
    <div className="lg-3d-stage" style={{ height }}>
      <div ref={containerRef} className="lg-3d-canvas" aria-label="Interactive 3D light liquid glass architecture" />
      <div className="lg-3d-hint">Click a node to inspect · drag to orbit · scroll to zoom</div>
      <div className="lg-3d-controls">
        <button
          type="button"
          className={`lg-pill-icon ${autoRotate ? "is-active" : ""}`}
          onClick={() => setAutoRotate((p) => !p)}
          title={autoRotate ? "Pause rotation" : "Resume rotation"}
          aria-label={autoRotate ? "Pause rotation" : "Resume rotation"}
        >
          {autoRotate ? <Pause size={14} /> : <Play size={14} />}
        </button>
        <button type="button" className="lg-pill-icon" onClick={handleReset} title="Reset view" aria-label="Reset 3D view">
          <RotateCcw size={14} />
        </button>
        <button type="button" className="lg-pill-icon" onClick={handleReset} title="Fit to view" aria-label="Fit 3D view">
          <Maximize2 size={14} />
        </button>
      </div>
      {!compact && (
        <div className="lg-3d-legend">
          {ZONES.map((z) => (
            <span key={z.name} className="lg-3d-legend-item">
              <span className="lg-zone-dot" style={{ background: `var(${z.token})` }} />
              {z.name}
            </span>
          ))}
        </div>
      )}
      {hovered && (
        <div
          className="lg-3d-tooltip"
          style={{
            left: Math.min(hovered.x + 14, (containerRef.current?.clientWidth ?? 400) - 220),
            top: Math.max(10, hovered.y - 54),
          }}
        >
          <strong>{hovered.node.name}</strong>
          <span className="mono">{hovered.node.file_path ?? hovered.node.qualified_name}</span>
        </div>
      )}
    </div>
  );
}
