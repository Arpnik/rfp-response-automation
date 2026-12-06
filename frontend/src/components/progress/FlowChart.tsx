import {
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useMemo } from 'react';
import type { ProgressNode, RfpProgress } from '../../api/types';
import { STATUS_LOOK } from './status';

const COL = 240;
const ROW = 100;

// Hand-placed grid (column, row): the main path runs down the middle, branches sit to the sides.
const GRID: Record<string, [number, number]> = {
  __start__: [2, -1.1],
  ingest: [2, 0],
  discover_shipper: [2, 1],
  parse_requirements: [2, 2],
  plan_routes: [2, 3],
  route_plan_approval: [2, 4],
  create_lane_references: [2, 5],
  send_pricing_requests: [2, 6],
  await_pricing_replies: [2, 7],
  parse_pricing_replies: [1, 8],
  send_pricing_followup: [3, 8],
  check_all_lanes_priced: [2, 9],
  pricing_review: [4, 9],
  create_proposal_reference: [2, 10],
  draft_quote: [2, 11],
  quote_approval: [2, 12],
  send_quote: [2, 13],
  await_shipper_reply: [2, 14],
  classify_shipper_reply: [2, 15],
  request_clarification: [0, 16],
  answer_shipper: [1, 16],
  kickoff_and_persist: [2, 16],
  record_rejection: [3, 16],
  kickoff_approval: [2, 17],
};

export interface FlowStart {
  label: string;
  sub: string;
}

type StepData = { n: ProgressNode; current: boolean };
type TerminalData = { label: string; sub?: string; reached: boolean; start?: boolean };

function StepNode({ data }: NodeProps<Node<StepData, 'step'>>) {
  const { n, current } = data;
  const look = STATUS_LOOK[n.status];
  const shape =
    n.kind === 'checkpoint' ? 'rounded-none border-l-8' : n.kind === 'wait' ? 'rounded-2xl' : 'rounded-lg';
  return (
    <div
      className={`w-[210px] cursor-pointer overflow-hidden border-2 bg-white text-xs shadow-sm ${shape} ${look.box
        .split(' ')
        .filter((c) => c.startsWith('border') || c.startsWith('ring') || c === 'animate-pulse')
        .join(' ')} ${current ? 'outline outline-2 outline-offset-2 outline-slate-700' : ''}`}
      title={`${n.label}: ${look.label}`}
    >
      <Handle type="target" position={Position.Top} className="!opacity-0" />
      <div
        className={`flex items-start gap-1 px-2.5 py-1 leading-tight font-semibold ${look.head} ${look.text}`}
      >
        <span aria-hidden>{n.kind === 'checkpoint' ? '⚑' : n.kind === 'wait' ? '✉' : look.icon}</span>
        <span className="break-words">{n.label}</span>
        {n.visits > 1 && (
          <span
            title={`${n.visits} agent steps recorded`}
            className="ml-auto pl-1 text-[10px] font-normal text-slate-500"
          >
            ×{n.visits}
          </span>
        )}
      </div>
      <div className="bg-white px-2.5 py-1">
        <span
          className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${look.pill}`}
        >
          {look.label}
        </span>
      </div>
      <Handle type="source" position={Position.Bottom} className="!opacity-0" />
    </div>
  );
}

function TerminalNode({ data }: NodeProps<Node<TerminalData, 'terminal'>>) {
  if (data.start)
    return (
      <div className="w-[210px] cursor-pointer rounded-lg border-2 border-slate-900 bg-slate-900 px-3 py-1.5 text-xs text-white shadow">
        <div className="leading-tight font-semibold">✉ {data.label}</div>
        {data.sub && (
          <div className="mt-0.5 break-words text-[10px] leading-snug text-slate-300">{data.sub}</div>
        )}
        <Handle type="source" position={Position.Bottom} className="!opacity-0" />
      </div>
    );
  return (
    <div
      className={`rounded-full border-2 px-3 py-0.5 text-[10px] font-semibold ${
        data.reached ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-900 bg-white text-slate-900'
      }`}
    >
      <Handle type="target" position={Position.Top} className="!opacity-0" />
      {data.label}
    </div>
  );
}

const nodeTypes = { step: StepNode, terminal: TerminalNode };

/** Full branching flowchart (Step Functions style): every graph node, the path taken, and loops. */
export function FlowChart({
  progress,
  start,
  onSelect,
}: {
  progress: RfpProgress;
  start: FlowStart;
  onSelect: (stage: string) => void;
}) {
  const { nodes, edges } = useMemo(() => layout(progress, start), [progress, start]);
  return (
    <div className="h-[640px] rounded-md border border-slate-200 bg-white">
      <ReactFlow
        // Always light, even when the OS is in dark mode (React Flow follows the OS by default).
        className="light"
        style={{ background: '#ffffff' }}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        // Open at a readable zoom on the node the run is at (or the start); pan or zoom out for the rest.
        onInit={(rf) => {
          const focus = nodes.find((n) => n.id === (progress.current_node ?? 'ingest')) ?? nodes[0];
          void rf.setCenter(focus.position.x + 100, focus.position.y + 120, { zoom: 0.9 });
        }}
        minZoom={0.25}
        maxZoom={1.5}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => {
          const stage = node.id === '__start__' ? 'intake' : (node.data as Partial<StepData>).n?.stage;
          if (stage) onSelect(stage);
        }}
      >
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}

function layout(p: RfpProgress, start: FlowStart): { nodes: Node[]; edges: Edge[] } {
  const pos = (col: number, row: number) => ({ x: col * COL, y: row * ROW });
  const nodes: Node[] = [
    {
      id: '__start__',
      type: 'terminal',
      position: pos(...GRID.__start__),
      data: { label: start.label, sub: start.sub, reached: true, start: true },
    },
  ];
  for (const n of p.nodes) {
    const [c, r] = GRID[n.id] ?? [4, 0];
    nodes.push({
      id: n.id,
      type: 'step',
      position: pos(c, r),
      data: { n, current: n.id === p.current_node },
    });
  }
  const edges: Edge[] = [];
  p.edges.forEach((e, i) => {
    let target = e.target;
    if (target === '__end__') {
      // One End marker per exit, placed beside (or under) the node that ends the run.
      target = `__end__${e.source}`;
      const [c, r] = GRID[e.source] ?? [4, 0];
      const below = e.source === 'kickoff_approval' || e.source === 'record_rejection';
      nodes.push({
        id: target,
        type: 'terminal',
        position: below ? pos(c + 0.3, r + 1) : pos(c + 1.05, r + 0.2),
        data: { label: 'End', reached: e.taken },
      });
    }
    // Arrows are black: the path the run took is solid and thicker, other branches dashed.
    edges.push({
      id: `e${i}`,
      source: e.source,
      target,
      type: 'smoothstep',
      label: e.label ?? undefined,
      animated: e.taken && e.target === p.current_node,
      style: {
        stroke: '#000000',
        strokeWidth: e.taken ? 2.2 : 1,
        strokeDasharray: e.taken ? undefined : '5 4',
      },
      labelStyle: { fontSize: 10, fill: '#000000', fontWeight: 600 },
      labelBgStyle: { fill: '#ffffff' },
      markerEnd: { type: MarkerType.ArrowClosed, color: '#000000', width: 14, height: 14 },
    });
  });
  return { nodes, edges };
}
