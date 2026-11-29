import React, { useState, useEffect } from 'react';
import { Activity, Cpu, CheckCircle2, AlertTriangle, XCircle, RefreshCw, Clock, Network, List, BarChart3 } from 'lucide-react';
import { studyService } from '../services/studyService';

const STATUS_BADGE = {
  completed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  running: 'bg-blue-50 text-blue-700 border-blue-200',
  pending: 'bg-amber-50 text-amber-700 border-amber-200',
  failed: 'bg-rose-50 text-rose-700 border-rose-200',
  idle: 'bg-slate-50 text-slate-600 border-slate-200',
};

const TABS = [
  { id: 'overview', label: 'Overview', icon: Activity },
  { id: 'network', label: 'Live Agent Map', icon: Network },
  { id: 'traces', label: 'Execution Traces', icon: List },
  { id: 'incidents', label: 'Incidents', icon: AlertTriangle },
  { id: 'insights', label: 'Insights', icon: BarChart3 },
];

export default function AgentMonitor() {
  const [activeTab, setActiveTab] = useState('overview');
  const [overview, setOverview] = useState(null);
  const [network, setNetwork] = useState({ nodes: [], edges: [] });
  const [executions, setExecutions] = useState([]);
  const [incidents, setIncidents] = useState([]);
  const [insights, setInsights] = useState(null);
  const [selectedTrace, setSelectedTrace] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadAll = async () => {
    try {
      setError(null);
      const [ov, net, ex, inc, ins] = await Promise.all([
        studyService.getAgentOverview(),
        studyService.getAgentNetwork(),
        studyService.getAgentExecutions(),
        studyService.getAgentIncidents(),
        studyService.getAgentInsights(),
      ]);
      setOverview(ov);
      setNetwork(net || { nodes: [], edges: [] });
      setExecutions(Array.isArray(ex) ? ex : []);
      setIncidents(Array.isArray(inc) ? inc : []);
      setInsights(ins);
    } catch (err) {
      setError(err.message || 'Failed to load agent monitoring data');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
    const timer = setInterval(loadAll, 5000);
    return () => clearInterval(timer);
  }, []);

  if (loading && !overview) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Cpu className="w-6 h-6 text-indigo-600" />
            AI Agent Monitor
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Real-time observability for NeuroLearn&apos;s orchestrator, learning agents, and adaptive scheduler.
          </p>
        </div>
        <button
          onClick={loadAll}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-white border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      {error && (
        <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-700 text-sm font-medium">
          {error}
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {TABS.map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              onClick={() => setActiveTab(t.id)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition shrink-0 ${
                activeTab === t.id
                  ? 'bg-indigo-600 text-white shadow-xs'
                  : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {t.label}
            </button>
          );
        })}
      </div>

      {/* Overview */}
      {activeTab === 'overview' && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-xs">
            <p className="text-xs font-semibold text-slate-500">System Health</p>
            <p className="text-2xl font-extrabold text-slate-900 mt-1">
              {overview?.systemHealth !== null && overview?.systemHealth !== undefined
                ? `${overview.systemHealth}%`
                : 'No execution data yet'}
            </p>
            <p className="text-xs text-slate-400 mt-1">Derived from recorded executions</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-xs">
            <p className="text-xs font-semibold text-slate-500">Registered Agents</p>
            <p className="text-2xl font-extrabold text-slate-900 mt-1">
              {overview?.activeAgentsCount ?? 0} / {overview?.registeredAgentsCount ?? 8}
            </p>
            <p className="text-xs text-slate-400 mt-1">Active / Total registered</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-xs">
            <p className="text-xs font-semibold text-slate-500">Workflow Executions</p>
            <p className="text-2xl font-extrabold text-slate-900 mt-1">{overview?.totalExecutions ?? 0}</p>
            <p className="text-xs text-slate-400 mt-1">Avg duration: {overview?.averageDurationMs ?? 0} ms</p>
          </div>
          <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-xs">
            <p className="text-xs font-semibold text-slate-500">Failed Executions</p>
            <p className="text-2xl font-extrabold text-rose-600 mt-1">{overview?.failedExecutions ?? 0}</p>
            <p className="text-xs text-slate-400 mt-1">Running now: {overview?.runningWorkflows ?? 0}</p>
          </div>
        </div>
      )}

      {/* Live Agent Network */}
      {activeTab === 'network' && (
        <div className="bg-white rounded-3xl border border-slate-200/80 p-6 shadow-xs space-y-4">
          <h2 className="text-base font-bold text-slate-900">Live Agent Network</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {network.nodes.map((node) => (
              <div key={node.id} className="rounded-2xl border border-slate-200 p-4 space-y-2 bg-slate-50/40">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-bold text-slate-900">{node.name}</span>
                  <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border uppercase ${STATUS_BADGE[node.status] || STATUS_BADGE.idle}`}>
                    {node.status}
                  </span>
                </div>
                <p className="text-xs text-slate-500">{node.role}</p>
                <div className="text-[11px] text-slate-400 pt-1 border-t border-slate-100 flex justify-between">
                  <span>Runs: {node.executionCount}</span>
                  <span>{node.lastExecutedAt ? new Date(node.lastExecutedAt).toLocaleTimeString() : 'Not yet executed'}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Execution Traces */}
      {activeTab === 'traces' && (
        <div className="bg-white rounded-3xl border border-slate-200/80 p-6 shadow-xs space-y-4">
          <h2 className="text-base font-bold text-slate-900">Execution Traces</h2>
          {executions.length === 0 ? (
            <p className="text-sm text-slate-500">No execution traces recorded yet. Submit a quiz or complete a study session to observe live traces.</p>
          ) : (
            <div className="divide-y divide-slate-100">
              {executions.map((ex) => (
                <div
                  key={ex.id}
                  onClick={() => setSelectedTrace(ex)}
                  className="py-3 flex items-center justify-between gap-4 cursor-pointer hover:bg-slate-50 px-2 rounded-xl"
                >
                  <div>
                    <p className="text-sm font-bold text-slate-900">{ex.agent_name} <span className="text-xs font-normal text-slate-500">({ex.trigger_type})</span></p>
                    <p className="text-xs text-slate-500">{ex.output_summary || ex.input_summary || 'Executed'}</p>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="text-xs text-slate-400">{ex.duration_ms != null ? `${ex.duration_ms} ms` : ''}</span>
                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border uppercase ${STATUS_BADGE[ex.status] || STATUS_BADGE.idle}`}>
                      {ex.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
          {selectedTrace && (
            <div className="mt-4 p-4 rounded-2xl bg-slate-50 border border-slate-200 text-xs space-y-1">
              <p><strong>Execution ID:</strong> {selectedTrace.id}</p>
              <p><strong>Workflow ID:</strong> {selectedTrace.workflow_id}</p>
              <p><strong>Started:</strong> {selectedTrace.started_at}</p>
              <p><strong>Input:</strong> {selectedTrace.input_summary || 'None'}</p>
              <p><strong>Output:</strong> {selectedTrace.output_summary || 'None'}</p>
            </div>
          )}
        </div>
      )}

      {/* Incidents */}
      {activeTab === 'incidents' && (
        <div className="bg-white rounded-3xl border border-slate-200/80 p-6 shadow-xs space-y-4">
          <h2 className="text-base font-bold text-slate-900">Incidents</h2>
          {incidents.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500 flex flex-col items-center gap-2">
              <CheckCircle2 className="w-8 h-8 text-emerald-500" />
              No recorded incidents. All monitored executions completed without errors.
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {incidents.map((inc) => (
                <div key={inc.id} className="py-3 flex items-start justify-between gap-4">
                  <div>
                    <p className="text-sm font-bold text-rose-700 flex items-center gap-1.5">
                      <XCircle className="w-4 h-4" /> {inc.agent_name} — {inc.error_category || 'Error'}
                    </p>
                    <p className="text-xs text-slate-500 mt-0.5">{inc.trigger_type} • {inc.started_at}</p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Insights */}
      {activeTab === 'insights' && (
        <div className="bg-white rounded-3xl border border-slate-200/80 p-6 shadow-xs space-y-4">
          <h2 className="text-base font-bold text-slate-900">Execution Insights</h2>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/70">
              <p className="text-xs text-slate-500">Success Rate</p>
              <p className="text-xl font-extrabold text-emerald-600 mt-1">{insights?.successRate ?? 0}%</p>
            </div>
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/70">
              <p className="text-xs text-slate-500">Failure Rate</p>
              <p className="text-xl font-extrabold text-rose-600 mt-1">{insights?.failureRate ?? 0}%</p>
            </div>
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/70">
              <p className="text-xs text-slate-500">Avg Duration</p>
              <p className="text-xl font-extrabold text-slate-900 mt-1">{insights?.averageDurationMs ?? 0} ms</p>
            </div>
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/70">
              <p className="text-xs text-slate-500">Top Agent</p>
              <p className="text-sm font-extrabold text-indigo-600 mt-2">{insights?.mostFrequentAgent || 'None'}</p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
