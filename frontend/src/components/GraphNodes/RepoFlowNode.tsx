import { memo } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  AlertTriangle,
  Box,
  Boxes,
  FileCode2,
  FlaskConical,
  FunctionSquare,
  Package,
} from "lucide-react";
import type { GraphNode } from "../../types/repomind";

export interface RepoFlowNodeData extends Record<string, unknown> {
  label: string;
  subtitle?: string;
  role: "center" | "caller" | "callee" | "module" | "level" | "test" | "unresolved" | "class" | "function";
  inCount?: number;
  outCount?: number;
  depth?: number;
  dimmed?: boolean;
  selected?: boolean;
  inCycle?: boolean;
  inPath?: boolean;
  showLabel?: boolean;
  node: GraphNode;
}

const ROLE_LABEL: Record<RepoFlowNodeData["role"], string> = {
  center: "Focused",
  caller: "Caller",
  callee: "Callee",
  module: "Module",
  level: "Impacted",
  test: "Test",
  unresolved: "External",
  class: "Class",
  function: "Function",
};

function RoleIcon({ role }: { role: RepoFlowNodeData["role"] }) {
  switch (role) {
    case "module":
      return <Boxes size={12} aria-hidden="true" />;
    case "class":
      return <Box size={12} aria-hidden="true" />;
    case "function":
    case "caller":
    case "callee":
    case "level":
      return <FunctionSquare size={12} aria-hidden="true" />;
    case "test":
      return <FlaskConical size={12} aria-hidden="true" />;
    case "unresolved":
      return <Package size={12} aria-hidden="true" />;
    default:
      return <FileCode2 size={12} aria-hidden="true" />;
  }
}

export const RepoFlowNode = memo(function RepoFlowNode({ data }: NodeProps) {
  const nodeData = data as RepoFlowNodeData;
  const role = nodeData.role ?? "module";
  const isSelected = Boolean(nodeData.selected);
  const isDimmed = Boolean(nodeData.dimmed);
  const inCycle = Boolean(nodeData.inCycle);
  const inPath = Boolean(nodeData.inPath);
  const showLabel = nodeData.showLabel !== false;

  const cls = [
    "rf-card",
    `rf-role-${role}`,
    isSelected ? "is-selected" : "",
    isDimmed ? "is-dimmed" : "",
    inCycle ? "is-cycle" : "",
    inPath ? "is-path" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const titleText = [
    nodeData.node?.qualified_name ?? nodeData.label,
    nodeData.node?.file_path ? `${nodeData.node.file_path}${nodeData.node.start_line ? `:${nodeData.node.start_line}` : ""}` : "",
    `type: ${nodeData.node?.symbol_type ?? nodeData.node?.node_kind ?? role}`,
  ]
    .filter(Boolean)
    .join("\n");

  return (
    <div className={cls} title={titleText}>
      <Handle type="target" position={Position.Left} className="rf-handle" />
      <div className="rf-card-top">
        <span className={`rf-role-tag rf-tag-${role}`}>
          {inCycle ? <AlertTriangle size={11} aria-hidden="true" /> : <RoleIcon role={role} />}
          <span>{nodeData.depth !== undefined && nodeData.depth > 0 ? `L${nodeData.depth}` : ROLE_LABEL[role]}</span>
        </span>
        {(nodeData.inCount !== undefined || nodeData.outCount !== undefined) && (
          <span className="rf-counts">
            {nodeData.inCount ?? 0}← · {nodeData.outCount ?? 0}→
          </span>
        )}
      </div>
      {showLabel && <div className="rf-card-title">{nodeData.label}</div>}
      {showLabel && nodeData.subtitle && <div className="rf-card-sub">{nodeData.subtitle}</div>}
      <Handle type="source" position={Position.Right} className="rf-handle" />
    </div>
  );
});
