import { Handle, Position, type NodeProps } from "@xyflow/react";
import type { GraphNode } from "../../types/repomind";

export interface RepoFlowNodeData extends Record<string, unknown> {
  label: string;
  subtitle?: string;
  role: "center" | "caller" | "callee" | "module" | "level" | "test" | "unresolved";
  inCount?: number;
  outCount?: number;
  dimmed?: boolean;
  selected?: boolean;
  node: GraphNode;
}

const ROLE_LABEL: Record<RepoFlowNodeData["role"], string> = {
  center: "Focused",
  caller: "Caller",
  callee: "Callee",
  module: "Module",
  level: "Impacted",
  test: "Test",
  unresolved: "Unresolved",
};

export function RepoFlowNode({ data }: NodeProps) {
  const nodeData = data as RepoFlowNodeData;
  const role = nodeData.role ?? "module";
  const isSelected = Boolean(nodeData.selected);
  const isDimmed = Boolean(nodeData.dimmed);

  return (
    <div
      className={`rf-card rf-role-${role} ${isSelected ? "is-selected" : ""} ${isDimmed ? "is-dimmed" : ""}`}
      title={nodeData.node?.qualified_name ?? nodeData.label}
    >
      <Handle type="target" position={Position.Left} className="rf-handle" />
      <div className="rf-card-top">
        <span className={`rf-role-tag rf-tag-${role}`}>{ROLE_LABEL[role]}</span>
        {(nodeData.inCount !== undefined || nodeData.outCount !== undefined) && (
          <span className="rf-counts">
            {nodeData.inCount ?? 0}← · {nodeData.outCount ?? 0}→
          </span>
        )}
      </div>
      <div className="rf-card-title">{nodeData.label}</div>
      {nodeData.subtitle && <div className="rf-card-sub">{nodeData.subtitle}</div>}
      <Handle type="source" position={Position.Right} className="rf-handle" />
    </div>
  );
}
