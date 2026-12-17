import type { Message } from "@langchain/langgraph-sdk";

import { resolveMarkdownArtifactURL } from "@/core/artifacts/utils";
import { getToolCalls } from "@/core/messages/tool-calls";

import {
  extractContentFromMessage,
  extractReasoningContentFromMessage,
  hasContent,
  isHiddenFromUIMessage,
  stripInternalMarkers,
} from "../messages/utils";

import type { AgentThread } from "./types";
import { titleOfThread } from "./utils";

/**
 * Optional debug switches for advanced exports.
 *
 * Bytedance/deer-flow issue #3107 BUG-006 explicitly prescribes that the
 * default export includes only the user-visible transcript and excludes
 * thinking/reasoning content, tool calls, tool results, hidden messages,
 * memory injection, and `<system-reminder>` payloads. These options let a
 * future "debug export" surface re-include any of those categories without
 * forking the formatter. They are not currently wired to any UI control —
 * callers that want them must construct the options object explicitly.
 */
export interface ExportOptions {
  includeReasoning?: boolean;
  includeToolCalls?: boolean;
  includeToolMessages?: boolean;
  includeHidden?: boolean;
}

export type ThreadExportFormat = "markdown" | "json";

function visibleMessages(
  messages: Message[],
  options: ExportOptions,
): Message[] {
  return messages.filter((message) => {
    if (!options.includeHidden && isHiddenFromUIMessage(message)) {
      return false;
    }
    if (!options.includeToolMessages && message.type === "tool") {
      return false;
    }
    return true;
  });
}

function formatMessageContent(message: Message): string {
  const text = extractContentFromMessage(message);
  if (!text) return "";
  // Defence-in-depth: even if a middleware-injected marker slipped through
  // the `hide_from_ui` filter, scrub every known internal tag before the
  // content lands in a user-visible export file.
  return stripInternalMarkers(text);
}

function formatToolCalls(message: Message): string {
  const calls = getToolCalls(message);
  return calls.map((call) => `- **工具：** \`${call.name}\``).join("\n");
}

export function formatThreadAsMarkdown(
  thread: AgentThread,
  messages: Message[],
  options: ExportOptions = {},
): string {
  const title = titleOfThread(thread, "未命名对话");
  const createdAt = thread.created_at ? new Date(thread.created_at) : undefined;
  const createdLabel =
    createdAt && Number.isFinite(createdAt.getTime())
      ? ` · 创建时间：${createdAt.toLocaleString("zh-CN")}`
      : "";

  function markdownContent(message: Message) {
    return formatMessageContent(message).replace(
      /!\[([^\]\n]*)\]\((\/mnt\/user-data\/(?:[^()\n]|\([^()\n]*\))+)\)/g,
      (_, alt: string, path: string) => {
        const url = new URL(
          resolveMarkdownArtifactURL(path, thread.thread_id),
          window.location.origin,
        );
        return `[${alt || "图片"}](<${url.href}>)（请在已登录的浏览器中打开）`;
      },
    );
  }

  const lines: string[] = [
    `# ${title}`,
    "",
    `*导出时间：${new Date().toLocaleString("zh-CN")}${createdLabel}*`,
    "",
    "---",
    "",
  ];

  for (const message of visibleMessages(messages, options)) {
    if (message.type === "human") {
      const content = markdownContent(message);
      if (content) {
        lines.push(`## 🧑 用户`, "", content, "", "---", "");
      }
    } else if (message.type === "ai") {
      const reasoning = options.includeReasoning
        ? extractReasoningContentFromMessage(message)
        : undefined;
      const content = markdownContent(message);
      const toolCalls = options.includeToolCalls
        ? formatToolCalls(message)
        : "";

      if (!content && !toolCalls && !reasoning) continue;

      lines.push(`## 🤖 助手`);

      if (reasoning) {
        lines.push(
          "",
          "<details>",
          "<summary>思考过程</summary>",
          "",
          reasoning,
          "",
          "</details>",
        );
      }

      if (toolCalls) {
        lines.push("", toolCalls);
      }

      if (content && hasContent(message)) {
        lines.push("", content);
      }

      lines.push("", "---", "");
    }
  }

  return lines.join("\n").trimEnd() + "\n";
}

interface JSONExportMessage {
  type: Message["type"];
  id: string | undefined;
  content: string;
  reasoning?: string;
  tool_calls?: unknown;
}

function buildJSONMessage(
  msg: Message,
  options: ExportOptions,
): JSONExportMessage | null {
  // Run the same sanitiser the Markdown path uses so the JSON `content`
  // field never carries inline `<think>...</think>` wrappers, content-array
  // thinking blocks, `<current_uploads>`/`<uploaded_files>` markers, or other
  // internal payloads.
  const content = formatMessageContent(msg);
  const reasoning =
    options.includeReasoning && msg.type === "ai"
      ? (extractReasoningContentFromMessage(msg) ?? undefined)
      : undefined;
  const calls = options.includeToolCalls ? getToolCalls(msg) : [];
  const toolCalls = calls.length ? calls : undefined;

  // Drop rows with no exportable payload (empty content + no opted-in
  // reasoning / tool_calls). Uses falsy semantics so `reasoning: ""` (the
  // empty string ``extractReasoningContentFromMessage`` can hand back) is
  // treated the same way Markdown's `!reasoning` continue does — otherwise
  // an opted-in but empty reasoning field would leak as `{reasoning: ""}`.
  if (!content && !reasoning && !toolCalls) {
    return null;
  }

  return {
    type: msg.type,
    id: msg.id,
    content,
    ...(reasoning !== undefined ? { reasoning } : {}),
    ...(toolCalls !== undefined ? { tool_calls: toolCalls } : {}),
  };
}

function buildExportData(
  thread: AgentThread,
  messages: Message[],
  options: ExportOptions = {},
) {
  return {
    title: titleOfThread(thread),
    thread_id: thread.thread_id,
    created_at: thread.created_at,
    exported_at: new Date().toISOString(),
    messages: visibleMessages(messages, options)
      .map((msg) => buildJSONMessage(msg, options))
      .filter((m): m is JSONExportMessage => m !== null),
  };
}

export function formatThreadAsJSON(
  thread: AgentThread,
  messages: Message[],
  options: ExportOptions = {},
): string {
  return JSON.stringify(buildExportData(thread, messages, options), null, 2);
}

export function formatChineseJSONDownload(
  thread: AgentThread,
  messages: Message[],
) {
  const data = buildExportData(thread, messages);
  const roles = {
    human: "用户",
    ai: "助手",
    system: "系统",
    tool: "工具",
    function: "函数",
    generic: "其他",
  };
  return JSON.stringify(
    {
      标题: titleOfThread(thread, "未命名对话"),
      对话编号: data.thread_id,
      创建时间: data.created_at,
      导出时间: data.exported_at,
      消息: data.messages.map(({ id, type, content }) => ({
        消息编号: id,
        角色: roles[type],
        内容: content,
      })),
    },
    null,
    2,
  );
}

function sanitizeFilename(name: string): string {
  return name.replace(/[^\p{L}\p{N}_\- ]/gu, "").trim() || "对话";
}

export function downloadAsFile(
  content: string,
  filename: string,
  mimeType: string,
) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export function exportThreadAsMarkdown(
  thread: AgentThread,
  messages: Message[],
) {
  const markdown = formatThreadAsMarkdown(thread, messages);
  const filename = `${sanitizeFilename(titleOfThread(thread, "未命名对话"))}.md`;
  downloadAsFile(markdown, filename, "text/markdown;charset=utf-8");
}

export function exportThreadAsJSON(thread: AgentThread, messages: Message[]) {
  const json = formatChineseJSONDownload(thread, messages);
  const filename = `${sanitizeFilename(titleOfThread(thread, "未命名对话"))}.json`;
  downloadAsFile(json, filename, "application/json;charset=utf-8");
}

export function exportThread(
  thread: AgentThread,
  messages: Message[],
  format: ThreadExportFormat,
) {
  if (format === "markdown") {
    exportThreadAsMarkdown(thread, messages);
  } else {
    exportThreadAsJSON(thread, messages);
  }
}
