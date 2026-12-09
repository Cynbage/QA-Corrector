import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Database,
  Eye,
  FileSearch,
  FileText,
  FileUp,
  Layers,
  Loader2,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { api } from "../../api/client";
import { DOC_TYPE_LABELS, DOC_TYPE_OPTIONS } from "../../constants";
import {
  fileExtension,
  formatDateTime,
  formatNumber,
} from "../../utils/format";
import { Drawer } from "../ui/Drawer";
import { ConfirmDialog } from "../ui/Modal";
import { useToast } from "../ui/Toast";

const FILE_STYLES = {
  pdf: {
    label: "PDF",
    className: "bg-rose-50 text-rose-600 ring-rose-100",
    icon: FileText,
  },
  md: {
    label: "MD",
    className: "bg-sky-50 text-sky-600 ring-sky-100",
    icon: FileText,
  },
  txt: {
    label: "TXT",
    className: "bg-slate-100 text-slate-500 ring-slate-200",
    icon: FileText,
  },
  correction: {
    label: "权威库",
    className: "bg-violet-50 text-violet-700 ring-violet-100",
    icon: ShieldCheck,
  },
};

function documentStyle(document) {
  if (document.file_type === "correction") return FILE_STYLES.correction;
  return FILE_STYLES[document.file_type] || FILE_STYLES.txt;
}

export default function KnowledgeView({ actor, refreshGlobals }) {
  const toast = useToast();
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [uploadFile, setUploadFile] = useState(null);
  const [form, setForm] = useState({
    company: "",
    reportPeriod: "",
    docType: "financial_report",
  });
  const [uploading, setUploading] = useState(false);
  const [seeding, setSeeding] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [confirm, setConfirm] = useState(null);
  const [chunkDrawer, setChunkDrawer] = useState({
    open: false,
    document: null,
    chunks: [],
    loading: false,
  });
  const fileInputRef = useRef(null);

  async function loadDocuments() {
    setLoading(true);
    try {
      const data = await api.listDocuments();
      setDocuments(Array.isArray(data) ? data : []);
    } catch (error) {
      toast.error("文档列表加载失败", error.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadDocuments();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const stats = useMemo(() => {
    const active = documents.filter((document) => document.status !== "deleted");
    return {
      count: active.length,
      chunks: active.reduce((sum, document) => sum + (document.chunk_count || 0), 0),
      verified: active.filter((document) => document.file_type === "correction").length,
    };
  }, [documents]);

  function acceptFile(file) {
    if (!file) return;
    const extension = fileExtension(file.name);
    if (!["txt", "md", "pdf"].includes(extension)) {
      toast.warning("不支持的文件类型", "仅支持 .txt / .md / .pdf 文档");
      return;
    }
    setUploadFile(file);
  }

  async function handleUpload() {
    if (!uploadFile) {
      toast.warning("请先选择文档", "支持拖拽或点击选择 .txt / .md / .pdf 文件");
      return;
    }
    setUploading(true);
    try {
      const document = await api.uploadDocument({
        file: uploadFile,
        company: form.company,
        reportPeriod: form.reportPeriod,
        docType: form.docType,
        actor,
      });
      toast.success(
        "文档已解析并写入混合索引",
        `${document.filename} · ${document.chunk_count} 个切片 · ${formatNumber(document.char_count)} 字`,
      );
      setUploadFile(null);
      setForm({ company: "", reportPeriod: "", docType: "financial_report" });
      if (fileInputRef.current) fileInputRef.current.value = "";
      await loadDocuments();
      refreshGlobals?.();
    } catch (error) {
      toast.error("上传失败", error.message);
    } finally {
      setUploading(false);
    }
  }

  async function handleSeed(resetAll = false) {
    const setBusy = resetAll ? setResetting : setSeeding;
    setBusy(true);
    try {
      const result = await api.seedCorpus(resetAll);
      toast.success(
        resetAll ? "演示环境已重置" : "预置语料已同步",
        `本次导入 ${result.seeded_count} 份文档，当前活跃切片 ${result.total_chunks} 条`,
      );
      setConfirm(null);
      setChunkDrawer({ open: false, document: null, chunks: [], loading: false });
      await loadDocuments();
      refreshGlobals?.();
    } catch (error) {
      toast.error(resetAll ? "重置失败" : "同步失败", error.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(document) {
    try {
      const result = await api.deleteDocument(document.id, actor);
      toast.success(
        "文档已软删除",
        `${result.filename} · 移除 ${result.deleted_chunk_count} 个切片并同步刷新索引`,
      );
      setConfirm(null);
      if (chunkDrawer.document?.id === document.id) {
        setChunkDrawer({ open: false, document: null, chunks: [], loading: false });
      }
      await loadDocuments();
      refreshGlobals?.();
    } catch (error) {
      toast.error("删除失败", error.message);
    }
  }

  async function openChunks(document) {
    setChunkDrawer({ open: true, document, chunks: [], loading: true });
    try {
      const chunks = await api.getDocumentChunks(document.id);
      setChunkDrawer({ open: true, document, chunks: chunks || [], loading: false });
    } catch (error) {
      toast.error("切片加载失败", error.message);
      setChunkDrawer((current) => ({ ...current, loading: false }));
    }
  }

  const busy = uploading || seeding || resetting;

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-3">
        {[
          {
            label: "馆藏文档",
            value: stats.count,
            unit: "份",
            icon: Database,
            tone: "text-indigo-600 bg-indigo-50",
          },
          {
            label: "活跃切片",
            value: stats.chunks,
            unit: "条",
            icon: Layers,
            tone: "text-sky-600 bg-sky-50",
          },
          {
            label: "权威纠错知识库",
            value: stats.verified,
            unit: "个",
            icon: ShieldCheck,
            tone: "text-violet-600 bg-violet-50",
          },
        ].map((item) => (
          <div key={item.label} className="card flex items-center gap-4 p-5">
            <span className={`flex h-11 w-11 items-center justify-center rounded-xl ${item.tone}`}>
              <item.icon size={20} />
            </span>
            <div>
              <p className="text-[11px] font-medium text-slate-400">{item.label}</p>
              <p className="mt-0.5 flex items-baseline gap-1">
                <span className="stat-value text-2xl text-slate-900">{item.value}</span>
                <span className="text-[11px] text-slate-400">{item.unit}</span>
              </p>
            </div>
          </div>
        ))}
      </div>

      <div className="grid gap-5 xl:grid-cols-[1.35fr_0.65fr]">
        <section className="card p-5">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                <UploadCloud size={16} className="text-indigo-500" />
                上传投研文档
              </h3>
              <p className="mt-1 text-[11px] text-slate-400">
                支持 TXT / Markdown / PDF，自动解析章节、主体、报告期并向量化切片
              </p>
            </div>
            <span className="badge bg-indigo-50 text-indigo-600">≤ 20 MB</span>
          </div>

          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              acceptFile(event.dataTransfer.files?.[0]);
            }}
            className={`mt-4 flex w-full flex-col items-center justify-center rounded-2xl border-2 border-dashed px-5 py-8 transition ${
              dragging
                ? "border-indigo-400 bg-indigo-50"
                : uploadFile
                  ? "border-emerald-300 bg-emerald-50/50"
                  : "border-slate-200 bg-slate-50/60 hover:border-indigo-300 hover:bg-indigo-50/40"
            }`}
          >
            <span
              className={`flex h-12 w-12 items-center justify-center rounded-2xl ${
                uploadFile ? "bg-emerald-100 text-emerald-600" : "bg-white text-indigo-500 shadow-sm"
              }`}
            >
              {uploadFile ? <CheckCircle2 size={22} /> : <FileUp size={22} />}
            </span>
            <p className="mt-3 text-xs font-semibold text-slate-700">
              {uploadFile ? uploadFile.name : "拖拽文档到此处，或点击选择文件"}
            </p>
            <p className="mt-1 text-[10px] text-slate-400">
              {uploadFile
                ? `${(uploadFile.size / 1024).toFixed(1)} KB · 已就绪，填写元数据后开始解析`
                : "TXT / MD / PDF · 留空元数据则由后端自动识别"}
            </p>
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".txt,.md,.pdf"
            className="hidden"
            onChange={(event) => acceptFile(event.target.files?.[0])}
          />

          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            <div>
              <label className="label" htmlFor="upload-company">
                公司主体
              </label>
              <input
                id="upload-company"
                className="input"
                placeholder="留空自动识别"
                value={form.company}
                onChange={(event) =>
                  setForm((current) => ({ ...current, company: event.target.value }))
                }
              />
            </div>
            <div>
              <label className="label" htmlFor="upload-period">
                报告期
              </label>
              <input
                id="upload-period"
                className="input"
                placeholder="如 2024Q3"
                value={form.reportPeriod}
                onChange={(event) =>
                  setForm((current) => ({ ...current, reportPeriod: event.target.value }))
                }
              />
            </div>
            <div>
              <label className="label" htmlFor="upload-type">
                文档类型
              </label>
              <select
                id="upload-type"
                className="input"
                value={form.docType}
                onChange={(event) =>
                  setForm((current) => ({ ...current, docType: event.target.value }))
                }
              >
                {DOC_TYPE_OPTIONS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <p className="text-[10px] text-slate-400">
              上传后自动执行：文本提取 → 金融语义切片 → 本地 BGE 向量化 → BM25 索引
            </p>
            <button
              type="button"
              className="btn-primary"
              onClick={handleUpload}
              disabled={uploading || !uploadFile}
            >
              {uploading ? <Loader2 size={15} className="animate-spin" /> : <UploadCloud size={15} />}
              {uploading ? "解析与向量化中…" : "上传并写入知识库"}
            </button>
          </div>
        </section>

        <section className="card flex flex-col justify-between p-5">
          <div>
            <h3 className="text-sm font-semibold text-slate-800">演示环境管理</h3>
            <p className="mt-1 text-[11px] leading-5 text-slate-400">
              同步 4 份预置投研语料；重置将清空全部文档、工单、问答历史与审计日志后重新初始化。
            </p>
          </div>
          <div className="mt-4 space-y-2.5">
            <button
              type="button"
              className="btn-secondary w-full justify-start"
              onClick={() => handleSeed(false)}
              disabled={busy}
            >
              {seeding ? <Loader2 size={15} className="animate-spin" /> : <RefreshCw size={15} />}
              同步预置语料
              <span className="ml-auto text-[10px] font-normal text-slate-400">幂等导入</span>
            </button>
            <button
              type="button"
              className="btn-secondary w-full justify-start text-rose-600 hover:bg-rose-50"
              onClick={() =>
                setConfirm({
                  type: "reset",
                  title: "重置整个演示环境？",
                  description:
                    "将清空全部文档、切片、纠错工单、问答历史与审计日志，并重新导入 4 份预置语料。此操作不可撤销。",
                  confirmLabel: "确认重置演示环境",
                })
              }
              disabled={busy}
            >
              <RotateCcw size={15} />
              重置演示环境
              <span className="ml-auto text-[10px] font-normal text-slate-400">危险操作</span>
            </button>
          </div>
          <div className="mt-4 rounded-xl border border-slate-100 bg-slate-50 px-3 py-2.5 text-[10px] leading-5 text-slate-400">
            提示：审核通过的人工纠错会挂载到「经审核人工纠错权威知识库」，并实时参与混合检索。
          </div>
        </section>
      </div>

      <section className="card overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Database size={15} className="text-slate-400" />
              馆藏文档与权威纠错库
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-400">
              共 {documents.length} 份文档 · 点击「查看切片」核验切片内容与来源类型
            </p>
          </div>
          <button type="button" className="btn-ghost btn-sm" onClick={loadDocuments} disabled={loading}>
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
            刷新
          </button>
        </div>

        {loading ? (
          <div className="space-y-3 p-5">
            <div className="skeleton h-12 w-full" />
            <div className="skeleton h-12 w-full" />
            <div className="skeleton h-12 w-full" />
          </div>
        ) : documents.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[980px] text-left">
              <thead>
                <tr className="border-b border-slate-100 bg-slate-50/70 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                  <th className="px-5 py-3">文档</th>
                  <th className="px-3 py-3">主体 / 报告期</th>
                  <th className="px-3 py-3">类型</th>
                  <th className="px-3 py-3 text-right">字数</th>
                  <th className="px-3 py-3 text-right">切片</th>
                  <th className="px-3 py-3">状态</th>
                  <th className="px-3 py-3">上传时间</th>
                  <th className="px-5 py-3 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {documents.map((document) => {
                  const meta = documentStyle(document);
                  const Icon = meta.icon;
                  return (
                    <tr key={document.id} className="text-xs transition hover:bg-slate-50/60">
                      <td className="px-5 py-3.5">
                        <div className="flex items-center gap-3">
                          <span
                            className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ring-1 ${meta.className}`}
                          >
                            <Icon size={16} />
                          </span>
                          <div className="min-w-0">
                            <p className="max-w-[300px] truncate font-semibold text-slate-800">
                              {document.filename}
                            </p>
                            <p className="mt-0.5 text-[10px] text-slate-400">
                              {meta.label} · {document.id.slice(0, 8)}…
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3.5">
                        <p className="font-medium text-slate-700">{document.company || "—"}</p>
                        <p className="mt-0.5 text-[10px] text-slate-400">
                          {document.report_period || "未标注"}
                        </p>
                      </td>
                      <td className="px-3 py-3.5">
                        <span className="badge bg-slate-100 text-slate-600">
                          {DOC_TYPE_LABELS[document.doc_type] || document.doc_type}
                        </span>
                      </td>
                      <td className="px-3 py-3.5 text-right tabular-nums text-slate-500">
                        {formatNumber(document.char_count)}
                      </td>
                      <td className="px-3 py-3.5 text-right font-semibold tabular-nums text-slate-700">
                        {document.chunk_count}
                      </td>
                      <td className="px-3 py-3.5">
                        <span className="badge bg-emerald-50 text-emerald-600">
                          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                          {document.status === "indexed" ? "已索引" : document.status}
                        </span>
                      </td>
                      <td className="px-3 py-3.5 text-[10px] text-slate-400">
                        {formatDateTime(document.created_at)}
                      </td>
                      <td className="px-5 py-3.5">
                        <div className="flex items-center justify-end gap-1">
                          <button
                            type="button"
                            className="btn-ghost btn-sm"
                            onClick={() => openChunks(document)}
                          >
                            <Eye size={13} />
                            查看切片
                          </button>
                          <button
                            type="button"
                            className="btn-ghost btn-sm text-rose-500 hover:bg-rose-50 hover:text-rose-700"
                            onClick={() =>
                              setConfirm({
                                type: "delete",
                                document,
                                title: "软删除该文档？",
                                description: `将把《${document.filename}》的 ${document.chunk_count} 个切片置为失效，并从混合索引中同步移除。文档记录保留为 deleted 状态，不再出现在列表中。`,
                                confirmLabel: "确认软删除",
                              })
                            }
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2 px-5 py-12 text-center">
            <FileSearch size={26} className="text-slate-300" />
            <p className="text-xs text-slate-400">知识库暂无文档，请上传或同步预置语料</p>
          </div>
        )}
      </section>

      <Drawer
        open={chunkDrawer.open}
        onClose={() =>
          setChunkDrawer({ open: false, document: null, chunks: [], loading: false })
        }
        title={chunkDrawer.document?.filename || "切片预览"}
        subtitle={
          chunkDrawer.document
            ? `${chunkDrawer.document.company || "未识别主体"} · ${chunkDrawer.document.report_period || "未标注报告期"} · ${chunkDrawer.document.chunk_count} 个活跃切片`
            : undefined
        }
        width="max-w-3xl"
      >
        {chunkDrawer.loading ? (
          <div className="space-y-3">
            <div className="skeleton h-24 w-full" />
            <div className="skeleton h-24 w-full" />
          </div>
        ) : chunkDrawer.chunks.length ? (
          <div className="space-y-3">
            {chunkDrawer.chunks.map((chunk) => {
              const verified = chunk.source_type === "verified_correction";
              return (
                <div
                  key={chunk.id}
                  className={`rounded-xl border p-4 ${
                    verified
                      ? "border-violet-200 bg-violet-50/40"
                      : "border-slate-200 bg-white"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="badge bg-slate-100 text-slate-600">
                        #{chunk.chunk_index + 1}
                      </span>
                      <span className="text-xs font-semibold text-slate-700">
                        {chunk.section_title || "正文"}
                      </span>
                      {chunk.page_num ? (
                        <span className="text-[10px] text-slate-400">Page {chunk.page_num}</span>
                      ) : null}
                    </div>
                    <span
                      className={`badge ${
                        verified
                          ? "bg-violet-100 text-violet-700"
                          : "bg-emerald-50 text-emerald-600"
                      }`}
                    >
                      {verified ? "🛡️ 双人复核权威纠错" : "文档切片"}
                    </span>
                  </div>
                  <p className="mt-2.5 whitespace-pre-line text-[11px] leading-6 text-slate-600">
                    {chunk.content}
                  </p>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2 py-12 text-center">
            <AlertCircle size={22} className="text-slate-300" />
            <p className="text-xs text-slate-400">该文档暂无活跃切片</p>
          </div>
        )}
      </Drawer>

      <ConfirmDialog
        open={Boolean(confirm)}
        title={confirm?.title}
        description={confirm?.description}
        confirmLabel={confirm?.confirmLabel}
        loading={confirm?.type === "reset" ? resetting : false}
        onCancel={() => setConfirm(null)}
        onConfirm={() => {
          if (!confirm) return;
          if (confirm.type === "reset") handleSeed(true);
          if (confirm.type === "delete") handleDelete(confirm.document);
        }}
      />
    </div>
  );
}
