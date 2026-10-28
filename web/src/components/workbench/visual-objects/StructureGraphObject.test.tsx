import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { StructureGraphObject } from "./StructureGraphObject";

vi.mock("@xyflow/react", () => ({
  Background: () => null,
  BackgroundVariant: { Dots: "dots" },
  Controls: () => null,
  ReactFlow: ({ nodes }: { nodes: { id: string; style: Record<string, string> }[] }) => (
    <div>{nodes.map((node) => <span key={node.id} data-testid={node.id} style={node.style}>{node.id}</span>)}</div>
  ),
}));

describe("BFS graph colors", () => {
  it("shows canonical white/gray/black colors even when a node is selected", () => {
    render(<StructureGraphObject selectedNodeId="active" object={{ id: "graph", type: "graph", nodes: [
      { id: "unseen", style: { color: "white" } },
      { id: "queued", style: { color: "gray" } },
      { id: "active", style: { color: "black" } },
    ], edges: [] }} />);
    expect(screen.getByTestId("unseen")).toHaveStyle({ background: "#FFFFFF", color: "#111827" });
    expect(screen.getByTestId("queued")).toHaveStyle({ background: "#808080" });
    expect(screen.getByTestId("active")).toHaveStyle({ background: "#111827", color: "#FFFFFF" });
  });
});
