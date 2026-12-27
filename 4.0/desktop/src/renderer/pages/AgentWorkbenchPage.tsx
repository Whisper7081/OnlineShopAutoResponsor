import { useState } from 'react';
import { Link } from 'react-router-dom';
import AdapterSchemaPanel from '../components/AdapterSchemaPanel';
import AgentDebugSandbox from '../components/AgentDebugSandbox';
import AgentExtensionsPanel from '../components/AgentExtensionsPanel';
import AgentTracePanel from '../components/AgentTracePanel';
import LlmRuntimePanel from '../components/LlmRuntimePanel';
import Icon from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
import Segmented, { type SegmentedOption } from '../components/ui/Segmented';

type WorkbenchTab = 'models' | 'extensions' | 'debug';

const TABS: ReadonlyArray<SegmentedOption<WorkbenchTab>> = [
  { value: 'models', label: '模型切换与运行态' },
  { value: 'extensions', label: '扩展控制面' },
  { value: 'debug', label: '在线调试沙盒 & Trace' },
];

/**
 * 独立的日常 Agent 工作台：应用级身份验证通过后可操作运行态与调试，
 * 配置写入仍统一留在「系统设置」。
 */
export default function AgentWorkbenchPage() {
  const [activeTab, setActiveTab] = useState<WorkbenchTab>('models');
  const [traceRefreshToken, setTraceRefreshToken] = useState(0);

  return (
    <div className="page-shell">
      <PageHeader
        eyebrow="AstrBot 控制面"
        title="Agent 工作台"
        description="运行态模型切换与连通性测试、平台扩展控制面，以及 mock 安全沙盒与调用链 Trace 排查。"
      />

      <div className="mb-4">
        <Segmented<WorkbenchTab>
          value={activeTab}
          options={TABS}
          onChange={setActiveTab}
          ariaLabel="Agent 工作台子页面"
        />
      </div>

      {activeTab === 'models' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent-100 bg-accent-50/60 px-4 py-3">
            <p className="text-xs leading-relaxed text-slate-600">
              这里仅操作后端运行态，不改写配置或密钥；模型地址、角色路由与独立 API Key
              请前往系统设置编辑并保存重启。
            </p>
            <Link to="/settings" className="btn btn-secondary btn-sm">
              <Icon name="sliders" size={14} />
              前往系统设置编辑模型与密钥
            </Link>
          </div>
          <section className="card p-5">
            <LlmRuntimePanel />
          </section>
        </div>
      )}

      {activeTab === 'extensions' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent-100 bg-accent-50/60 px-4 py-3">
            <p className="text-xs leading-relaxed text-slate-600">
              平台适配器、MCP 工具、Persona、插件与 UMO 定时任务的运行态都汇总在这里；MCP
              与人设配置请到系统设置保存。
            </p>
            <Link to="/settings" className="btn btn-secondary btn-sm">
              <Icon name="sliders" size={14} />
              前往系统设置编辑 MCP/人设
            </Link>
          </div>
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-card">
            <AdapterSchemaPanel />
          </section>
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-card">
            <AgentExtensionsPanel />
          </section>
        </div>
      )}

      {activeTab === 'debug' && (
        <div className="grid gap-4 xl:grid-cols-2">
          <AgentDebugSandbox onReplied={() => setTraceRefreshToken((value) => value + 1)} />
          <section className="card p-4">
            <AgentTracePanel mode="global" limit={50} refreshToken={traceRefreshToken} />
          </section>
        </div>
      )}
    </div>
  );
}
