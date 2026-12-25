import type { GraphEdge, GraphNode, SerializedGraph, SymbolSummaryItem } from "../types/repomind";

export type GroupId = "control" | "automation" | "inspection" | "integrations";

export interface GroupPalette {
  id: GroupId;
  title: string;
  description: string;
  fill: string;
  border: string;
  accent: string;
  hexFill: number;
  hexBorder: number;
  hexAccent: number;
  layer: number; // 0 = top, 1 = middle, 2 = bottom
}

export const GROUP_DEFS: Record<GroupId, GroupPalette> = {
  control: {
    id: "control",
    title: "RUN AND CONTROL",
    description: "Entry points, APIs, CLI and orchestration",
    fill: "var(--zone-control-fill)",
    border: "var(--zone-control-border)",
    accent: "var(--zone-control-accent)",
    hexFill: 0xdce4fd,
    hexBorder: 0x8ea2e8,
    hexAccent: 0x4f6bd8,
    layer: 0,
  },
  automation: {
    id: "automation",
    title: "AUTOMATION",
    description: "Core logic, parsers, engines and services",
    fill: "var(--zone-auto-fill)",
    border: "var(--zone-auto-border)",
    accent: "var(--zone-auto-accent)",
    hexFill: 0xf8e6dc,
    hexBorder: 0xe0a98a,
    hexAccent: 0xc2693f,
    layer: 1,
  },
  inspection: {
    id: "inspection",
    title: "INSPECTION",
    description: "Tests, evaluation, metrics and checks",
    fill: "var(--zone-inspect-fill)",
    border: "var(--zone-inspect-border)",
    accent: "var(--zone-inspect-accent)",
    hexFill: 0xd9ede6,
    hexBorder: 0x86bfad,
    hexAccent: 0x2f8f76,
    layer: 1,
  },
  integrations: {
    id: "integrations",
    title: "INTEGRATIONS",
    description: "Storage, database, config and external tools",
    fill: "var(--zone-integ-fill)",
    border: "var(--zone-integ-border)",
    accent: "var(--zone-integ-accent)",
    hexFill: 0xf9ddea,
    hexBorder: 0xdd93b6,
    hexAccent: 0xb8457f,
    layer: 2,
  },
};

export interface DiagramItem {
  id: string;
  label: string;
  subtitle: string;
  groupId: GroupId;
  kind: "group" | "module" | "symbol" | "actor" | "more";
  count?: number;
  rawNode?: GraphNode;
  rawSymbol?: SymbolSummaryItem;
  hiddenCount?: number;
}

export interface DiagramLink {
  id: string;
  sourceId: string;
  targetId: string;
  label: string;
  count: number;
  dashed: boolean;
}

export interface DiagramSceneData {
  level: 1 | 2 | 3;
  activeGroupId: GroupId | null;
  activeModuleId: string | null;
  groups: GroupPalette[];
  items: DiagramItem[];
  links: DiagramLink[];
  totalComponents: number;
  totalConnections: number;
}

const MAX_VISIBLE_NODES = 25;

export function classifyGroup(node: { file_path?: string | null; qualified_name?: string; name?: string; node_kind?: string }): GroupId {
  const hay = `${node.file_path ?? ""} ${node.qualified_name ?? ""} ${node.name ?? ""}`.toLowerCase();
  if (/(test|eval|bench|audit|metric|check|spec)/.test(hay)) return "inspection";
  if (/(storage|db|sqlite|sql|schema|config|mcp|client|ext:|external|repo_store|cache)/.test(hay) || node.node_kind === "external") {
    return "integrations";
  }
  if (/(api|route|endpoint|server|app\b|cli|main|frontend|ui|web|controller|handler)/.test(hay)) {
    return "control";
  }
  return "automation";
}

function isActorOrEntry(node: GraphNode): boolean {
  const n = `${node.name} ${node.file_path ?? ""}`.toLowerCase();
  return /(__main__|main\.py|app\.py|server\.py|cli\.py|index\.ts|create_app|handle_)/.test(n);
}

function humanLabel(raw: string): string {
  const parts = raw.replace(/\\/g, "/").split("/").filter(Boolean);
  const file = parts.pop() ?? raw;
  const parent = parts.pop() ?? "";
  const stem = file.replace(/\.(py|ts|tsx|js|jsx|mjs|cjs|go|rs|java|md)$/i, "");
  if (stem === "__main__") {
    return parent ? `${capitalizeWords(parent)} entry` : "Main entry";
  }
  if (stem === "__init__") {
    return parent ? `${capitalizeWords(parent)} package` : "Package init";
  }
  const clean = capitalizeWords(stem);
  return clean || raw;
}

function capitalizeWords(raw: string): string {
  const ACRONYMS = new Set(["api", "cli", "ui", "db", "sql", "mcp", "rag", "llm", "ast", "http", "url", "id", "sdk", "fts"]);
  return raw
    .replace(/[_-]+/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .map((word, idx) => {
      const lower = word.toLowerCase();
      if (ACRONYMS.has(lower)) return lower.toUpperCase();
      if (idx === 0) return lower.charAt(0).toUpperCase() + lower.slice(1);
      return lower;
    })
    .join(" ");
}

function shortDisambiguatedSubtitle(filePath: string | null | undefined, allPaths: string[], fallback: string): string {
  if (!filePath) return fallback;
  const norm = filePath.replace(/\\/g, "/");
  const segs = norm.split("/").filter(Boolean);
  const base = segs[segs.length - 1] ?? norm;
  const duplicates = allPaths.filter((p) => p.replace(/\\/g, "/").split("/").pop() === base).length;
  if (duplicates > 1 && segs.length >= 2) {
    return `${segs[segs.length - 2]}/${base}`;
  }
  return base;
}

function plainVerb(rel: string, targetGroup: GroupId, count: number): string {
  const base =
    rel === "TESTS" || targetGroup === "inspection"
      ? "tests"
      : targetGroup === "integrations"
        ? "reads/writes"
        : targetGroup === "control"
          ? "serves"
          : rel === "CALLS"
            ? "calls"
            : rel === "INHERITS"
              ? "extends"
              : "uses";
  return count > 1 ? `${base} · ${count}` : base;
}

export function buildDiagramScene(
  graph: SerializedGraph | null,
  symbols: SymbolSummaryItem[],
  level: 1 | 2 | 3,
  activeGroupId: GroupId | null,
  activeModuleId: string | null,
  showAllInLevel = false,
): DiagramSceneData {
  const allNodes = graph?.nodes ?? [];
  const allEdges = graph?.edges ?? [];

  if (allNodes.length === 0) {
    return {
      level,
      activeGroupId,
      activeModuleId,
      groups: [],
      items: [],
      links: [],
      totalComponents: 0,
      totalConnections: 0,
    };
  }

  // Degree map for ranking important modules/entry points first
  const degree = new Map<string, number>();
  for (const e of allEdges) {
    degree.set(e.source_id, (degree.get(e.source_id) ?? 0) + 1);
    degree.set(e.target_id, (degree.get(e.target_id) ?? 0) + 1);
  }

  const nodeGroupMap = new Map<string, GroupId>();
  const groupBuckets: Record<GroupId, GraphNode[]> = {
    control: [],
    automation: [],
    inspection: [],
    integrations: [],
  };

  for (const n of allNodes) {
    const gid = classifyGroup(n);
    nodeGroupMap.set(n.id, gid);
    groupBuckets[gid].push(n);
  }

  // LEVEL 3: Functions/symbols inside the selected module
  if (level === 3 && activeModuleId) {
    const modNode = allNodes.find((n) => n.id === activeModuleId);
    const modPath = modNode?.file_path ?? "";
    const modGroup = modNode ? (nodeGroupMap.get(modNode.id) ?? "automation") : "automation";
    const modSyms = symbols
      .filter((s) => modPath && s.file_path === modPath)
      .sort((a, b) => (b.caller_count + b.callee_count) - (a.caller_count + a.callee_count) || a.start_line - b.start_line);

    const limit = showAllInLevel ? modSyms.length : Math.min(modSyms.length, MAX_VISIBLE_NODES);
    const visible = modSyms.slice(0, limit);
    const items: DiagramItem[] = visible.map((s) => ({
      id: s.id,
      label: s.name,
      subtitle: `${s.symbol_type.toLowerCase()} · L${s.start_line}`,
      groupId: modGroup,
      kind: "symbol",
      rawSymbol: s,
    }));
    if (modSyms.length > visible.length) {
      items.push({
        id: `more:${activeModuleId}`,
        label: `+${modSyms.length - visible.length} more`,
        subtitle: "Click to expand",
        groupId: modGroup,
        kind: "more",
        hiddenCount: modSyms.length - visible.length,
      });
    }

    // Link functions sequentially inside the module only as visual flow if caller counts exist; no fake edges
    return {
      level: 3,
      activeGroupId: modGroup,
      activeModuleId,
      groups: [GROUP_DEFS[modGroup]],
      items,
      links: [],
      totalComponents: modSyms.length,
      totalConnections: 0,
    };
  }

  // LEVEL 2: Modules inside a specific group
  if (level === 2 && activeGroupId) {
    const bucket = [...groupBuckets[activeGroupId]].sort(
      (a, b) => (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0) || a.name.localeCompare(b.name),
    );
    const cap = showAllInLevel ? bucket.length : MAX_VISIBLE_NODES;
    const shown = bucket.slice(0, cap);
    const shownIds = new Set(shown.map((n) => n.id));
    const shownPaths = shown.map((n) => n.file_path ?? "").filter(Boolean);
    const items: DiagramItem[] = shown.map((n) => ({
      id: n.id,
      label: humanLabel(n.file_path ?? n.name),
      subtitle: shortDisambiguatedSubtitle(n.file_path, shownPaths, n.node_kind),
      groupId: activeGroupId,
      kind: isActorOrEntry(n) ? "actor" : "module",
      rawNode: n,
    }));
    if (bucket.length > shown.length) {
      items.push({
        id: `more:${activeGroupId}`,
        label: `+${bucket.length - shown.length} more`,
        subtitle: "Show all modules",
        groupId: activeGroupId,
        kind: "more",
        hiddenCount: bucket.length - shown.length,
      });
    }

    const merged = mergeEdges(
      allEdges.filter((e) => shownIds.has(e.source_id) && shownIds.has(e.target_id)),
      nodeGroupMap,
    );
    return {
      level: 2,
      activeGroupId,
      activeModuleId: null,
      groups: [GROUP_DEFS[activeGroupId]],
      items,
      links: merged,
      totalComponents: bucket.length,
      totalConnections: merged.length,
    };
  }

  // LEVEL 1 (Default): Clean overview of the 4 pastel groups with top representative cards (<=25 total!)
  const activeGroups = (["control", "automation", "inspection", "integrations"] as GroupId[])
    .filter((gid) => groupBuckets[gid].length > 0)
    .map((gid) => GROUP_DEFS[gid]);

  const perGroupCap = activeGroups.length > 3 ? 4 : 5;
  const items: DiagramItem[] = [];
  const itemGroupMap = new Map<string, GroupId>();
  const repNodeToItemId = new Map<string, string>();
  const chosenAllPaths: string[] = [];

  for (const g of activeGroups) {
    const sorted = [...groupBuckets[g.id]].sort(
      (a, b) => (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0) || a.name.localeCompare(b.name),
    );
    for (const n of sorted.slice(0, perGroupCap)) {
      if (n.file_path) chosenAllPaths.push(n.file_path);
    }
  }

  for (const g of activeGroups) {
    const sorted = [...groupBuckets[g.id]].sort(
      (a, b) => (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0) || a.name.localeCompare(b.name),
    );
    const chosen = sorted.slice(0, perGroupCap);
    for (const n of chosen) {
      items.push({
        id: n.id,
        label: humanLabel(n.file_path ?? n.name),
        subtitle: shortDisambiguatedSubtitle(n.file_path, chosenAllPaths, n.node_kind),
        groupId: g.id,
        kind: isActorOrEntry(n) ? "actor" : "module",
        rawNode: n,
      });
      itemGroupMap.set(n.id, g.id);
      repNodeToItemId.set(n.id, n.id);
    }
    if (sorted.length > chosen.length) {
      const moreId = `group-more:${g.id}`;
      items.push({
        id: moreId,
        label: `+${sorted.length - chosen.length} more`,
        subtitle: `Explore ${g.title.toLowerCase()}`,
        groupId: g.id,
        kind: "more",
        hiddenCount: sorted.length - chosen.length,
      });
      itemGroupMap.set(moreId, g.id);
      for (const hidden of sorted.slice(perGroupCap)) {
        repNodeToItemId.set(hidden.id, moreId);
      }
    }
  }

  // Merge edges cleanly between visible items / "+N more" buckets (never draws thousands!)
  const linkBuckets = new Map<string, { source: string; target: string; rel: string; count: number; dashed: boolean }>();
  for (const e of allEdges) {
    const src = repNodeToItemId.get(e.source_id);
    const dst = repNodeToItemId.get(e.target_id);
    if (!src || !dst || src === dst) continue;
    const key = `${src}->${dst}`;
    const existing = linkBuckets.get(key);
    if (existing) {
      existing.count += 1;
    } else {
      linkBuckets.set(key, {
        source: src,
        target: dst,
        rel: e.relationship,
        count: 1,
        dashed: e.relationship !== "CALLS",
      });
    }
  }

  // Keep highest-count edges (clean, readable GitDiagram feel)
  const links: DiagramLink[] = [...linkBuckets.values()]
    .sort((a, b) => b.count - a.count)
    .slice(0, 26)
    .map((b) => {
      const tgtGroup = itemGroupMap.get(b.target) ?? "automation";
      return {
        id: `lnk:${b.source}->${b.target}`,
        sourceId: b.source,
        targetId: b.target,
        label: plainVerb(b.rel, tgtGroup, b.count),
        count: b.count,
        dashed: b.dashed,
      };
    });

  return {
    level: 1,
    activeGroupId: null,
    activeModuleId: null,
    groups: activeGroups,
    items,
    links,
    totalComponents: allNodes.length,
    totalConnections: allEdges.length,
  };
}

function mergeEdges(edges: GraphEdge[], nodeGroupMap: Map<string, GroupId>): DiagramLink[] {
  const buckets = new Map<string, { source: string; target: string; rel: string; count: number; dashed: boolean }>();
  for (const e of edges) {
    if (e.source_id === e.target_id) continue;
    const key = `${e.source_id}->${e.target_id}`;
    const ex = buckets.get(key);
    if (ex) ex.count += 1;
    else {
      buckets.set(key, {
        source: e.source_id,
        target: e.target_id,
        rel: e.relationship,
        count: 1,
        dashed: e.relationship !== "CALLS",
      });
    }
  }
  return [...buckets.values()]
    .sort((a, b) => b.count - a.count)
    .slice(0, 30)
    .map((b) => ({
      id: `lnk:${b.source}->${b.target}`,
      sourceId: b.source,
      targetId: b.target,
      label: plainVerb(b.rel, nodeGroupMap.get(b.target) ?? "automation", b.count),
      count: b.count,
      dashed: b.dashed,
    }));
}

export function buildGroupSummaryLinks(scene: DiagramSceneData): DiagramLink[] {
  const itemGroup = new Map<string, GroupId>();
  for (const it of scene.items) itemGroup.set(it.id, it.groupId);
  const buckets = new Map<string, { source: GroupId; target: GroupId; count: number }>();
  for (const l of scene.links) {
    const sg = itemGroup.get(l.sourceId);
    const tg = itemGroup.get(l.targetId);
    if (!sg || !tg || sg === tg) continue;
    const key = `${sg}->${tg}`;
    const ex = buckets.get(key);
    if (ex) ex.count += l.count;
    else buckets.set(key, { source: sg, target: tg, count: l.count });
  }
  return [...buckets.values()].map((b) => ({
    id: `grp:${b.source}->${b.target}`,
    sourceId: b.source,
    targetId: b.target,
    label: plainVerb("IMPORTS", b.target, b.count),
    count: b.count,
    dashed: false,
  }));
}
