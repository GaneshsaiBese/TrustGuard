"use client";

import { useState } from "react";

export type GraphData = { nodes: any[]; edges: any[]; risk_score: number; cluster_count: number };

export default function FraudGraph({ graph }: { graph: GraphData }) {
  const nodes = graph?.nodes || [];
  const edges = graph?.edges || [];
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const position = (index: number) => {
    const angle = (index / Math.max(1, nodes.length)) * Math.PI * 2;
    return { x: 400 + Math.cos(angle) * 260, y: 300 + Math.sin(angle) * 210 };
  };
  const find = (id: string) => nodes.findIndex(n => n.id === id);
  return (
    <div className="graph-shell">
      <svg viewBox="0 0 800 600" role="img" aria-label="Identity fraud relationship graph">
        {edges.map((edge, i) => {
          const a = position(find(edge.source));
          const b = position(find(edge.target));
          return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={`graph-edge ${edge.type} ${selectedNode && edge.source !== selectedNode && edge.target !== selectedNode ? "dimmed" : ""}`} />;
        })}
        {nodes.map((node, i) => {
          const p = position(i);
          return (
            <g key={node.id}>
              <circle
                cx={p.x}
                cy={p.y}
                r={node.type === "indicator" ? 38 : 48}
                className={`${node.type === "indicator" ? "indicator-node" : "case-node"} ${selectedNode === node.id ? "selected" : ""}`}
                onClick={() => setSelectedNode(selectedNode === node.id ? null : node.id)}
                role="button"
                tabIndex={0}
                onKeyDown={event => {
                  if (event.key === "Enter" || event.key === " ") setSelectedNode(selectedNode === node.id ? null : node.id);
                }}
              />
              <text x={p.x} y={p.y + 64} textAnchor="middle" className="graph-label">{String(node.name).slice(0, 18)}</text>
            </g>
          );
        })}
      </svg>
      <div className="graph-meta">
        {selectedNode && <span>Selected: <strong>{nodes.find(node => node.id === selectedNode)?.name}</strong></span>}
        <span>Cluster count: <strong>{graph?.cluster_count || 0}</strong></span><span>Ring risk: <strong>{Math.round((graph?.risk_score || 0) * 100)}%</strong></span>
      </div>
    </div>
  );
}
