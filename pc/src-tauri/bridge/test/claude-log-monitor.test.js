"use strict";

/*
 * [Input] Synthetic Claude transcript JSONL files with lifecycle, tool, and usage records.
 * [Output] Regression coverage for Claude session cards, per-Session/current-day token accounting, deduplication, and non-blocking process probes.
 * [Pos] Unit tests for the managed bridge's Claude transcript monitor.
 * [Sync] If Claude transcript monitor behavior changes, update `pc/.folder.md`.
 */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const ClaudeLogMonitor = require("../agents/claude-log-monitor");

function writeJsonl(filePath, lines) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, `${lines.map((line) => JSON.stringify(line)).join("\n")}\n`);
}

test("ClaudeLogMonitor emits completed display payloads per session file", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-"));
  try {
    const root = path.join(home, ".claude", "projects");
    const first = path.join(root, "-tmp-one", "session-one.jsonl");
    const second = path.join(root, "-tmp-two", "session-two.jsonl");

    writeJsonl(first, [
      {
        type: "user",
        sessionId: "session-one",
        cwd: "/tmp/one",
        message: { role: "user", content: "请修复登录报错" },
      },
      {
        type: "assistant",
        sessionId: "session-one",
        cwd: "/tmp/one",
        message: {
          role: "assistant",
          content: [{ type: "text", text: "登录报错已经修复，并补了回归测试。" }],
          usage: { input_tokens: 12, output_tokens: 34 },
        },
      },
    ]);

    writeJsonl(second, [
      {
        type: "user",
        sessionId: "session-two",
        cwd: "/tmp/two",
        message: { role: "user", content: "优化设备状态展示" },
      },
      {
        type: "assistant",
        sessionId: "session-two",
        cwd: "/tmp/two",
        message: {
          role: "assistant",
          content: [{ type: "text", text: "设备状态展示已支持多个完成结果。" }],
        },
      },
    ]);

    const events = [];
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      INITIAL_TAIL_BYTES: 0,
      HEARTBEAT_MS: 3600000,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (sessionId, state, event, extra) => {
      events.push({ sessionId, state, event, extra });
    });

    monitor.pollSessions();

    const doneEvents = events.filter((item) => item.event === "claude:assistant_message");
    assert.equal(doneEvents.length, 2);
    assert.deepEqual(doneEvents.map((item) => item.sessionId).sort(), ["session-one", "session-two"]);
    assert.equal(doneEvents.find((item) => item.sessionId === "session-one").state, "done");
    assert.match(doneEvents.find((item) => item.sessionId === "session-one").extra.display.content, /登录报错已经修复/);
    assert.equal(doneEvents.find((item) => item.sessionId === "session-one").extra.tokenUsage.totalTokens, 46);
    assert.match(doneEvents.find((item) => item.sessionId === "session-two").extra.display.content, /多个完成结果/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test("ClaudeLogMonitor accumulates session usage and deduplicates repeated message ids", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-token-"));
  try {
    const root = path.join(home, ".claude", "projects");
    const file = path.join(root, "-tmp-token", "session-token.jsonl");
    writeJsonl(file, [
      {
        type: "user",
        sessionId: "session-token",
        uuid: "user-entry",
        message: { role: "user", content: "统计本会话 token" },
      },
      {
        type: "assistant",
        sessionId: "session-token",
        uuid: "assistant-entry-a",
        message: {
          id: "message-a",
          role: "assistant",
          content: "第一轮",
          usage: { input_tokens: 10, output_tokens: 20 },
        },
      },
      {
        type: "assistant",
        sessionId: "session-token",
        uuid: "assistant-entry-b",
        message: {
          id: "message-b",
          role: "assistant",
          content: "第二轮",
          usage: { input_tokens: 5, output_tokens: 15 },
        },
      },
      {
        type: "assistant",
        sessionId: "session-token",
        uuid: "assistant-entry-b-duplicate",
        message: {
          id: "message-b",
          role: "assistant",
          content: "第二轮重复快照",
          usage: { input_tokens: 5, output_tokens: 15 },
        },
      },
    ]);

    const events = [];
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      INITIAL_TAIL_BYTES: 0,
      HEARTBEAT_MS: 3600000,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (sessionId, state, event, extra) => {
      events.push({ sessionId, state, event, extra });
    });

    monitor.pollSessions();

    const completed = events.filter((item) => item.event === "claude:assistant_message").at(-1);
    assert.equal(completed.extra.tokenUsage.totalTokens, 50);
    assert.equal(completed.extra.tokenUsage.inputTokens, 15);
    assert.equal(completed.extra.tokenUsage.outputTokens, 35);
    assert.equal(completed.extra.tokenUsage.lastInputTokens, 5);
    assert.equal(completed.extra.tokenUsage.lastTotalTokens, 20);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test("ClaudeLogMonitor aggregates today's token totals across sessions", () => {
  const events = [];
  const monitor = new ClaudeLogMonitor({
    PROJECTS_ROOT: "/tmp/unused-claude-projects",
    PROCESS_NAMES_UNIX: [],
    PROCESS_NAMES_WIN: [],
  }, (sessionId, state, event, extra) => {
    events.push({ sessionId, state, event, extra });
  });
  const first = monitor.createEntry("daily-a.jsonl", 0, false);
  const second = monitor.createEntry("daily-b.jsonl", 0, false);
  const timestamp = new Date().toISOString();

  monitor.processLine(JSON.stringify({
    timestamp,
    type: "assistant",
    sessionId: "daily-a",
    uuid: "daily-a-message",
    message: {
      id: "daily-a-message",
      role: "assistant",
      content: "第一条",
      usage: { input_tokens: 40, output_tokens: 10 },
    },
  }), first);
  monitor.processLine(JSON.stringify({
    timestamp,
    type: "assistant",
    sessionId: "daily-b",
    uuid: "daily-b-message",
    message: {
      id: "daily-b-message",
      role: "assistant",
      content: "第二条",
      usage: { input_tokens: 60, output_tokens: 20 },
    },
  }), second);

  const daily = events.at(-1).extra.dailyTokenUsage;
  assert.equal(daily.totalTokens, 130);
  assert.equal(daily.inputTokens, 100);
  assert.equal(daily.outputTokens, 30);
});

test("ClaudeLogMonitor resets per-session daily totals after the local day changes", () => {
  const events = [];
  const monitor = new ClaudeLogMonitor({
    PROJECTS_ROOT: "/tmp/unused-claude-projects",
    PROCESS_NAMES_UNIX: [],
    PROCESS_NAMES_WIN: [],
  }, (_sessionId, _state, _event, extra) => events.push(extra));
  const entry = monitor.createEntry("daily-rollover.jsonl", 0, false);
  entry.dailyUsageDayKey = "2000-01-01";
  entry.dailyTokenUsage = { totalTokens: 900, inputTokens: 700, outputTokens: 200 };
  entry.dailyTokenUsageEventIds.add("old-event");

  monitor.processLine(JSON.stringify({
    timestamp: new Date().toISOString(),
    type: "assistant",
    sessionId: "daily-rollover",
    uuid: "new-event",
    message: {
      id: "new-event",
      role: "assistant",
      content: "新一天",
      usage: { input_tokens: 8, output_tokens: 2 },
    },
  }), entry);

  const daily = events.at(-1).dailyTokenUsage;
  assert.equal(daily.totalTokens, 10);
  assert.equal(daily.inputTokens, 8);
  assert.equal(daily.outputTokens, 2);
});

test("ClaudeLogMonitor emits a non-visible daily snapshot during startup", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-daily-start-"));
  try {
    const root = path.join(home, "projects");
    const filePath = path.join(root, "project-a", "daily.jsonl");
    const events = [];
    writeJsonl(filePath, [{
      timestamp: new Date().toISOString(),
      type: "assistant",
      sessionId: "daily-start",
      uuid: "daily-start-message",
      message: {
        id: "daily-start-message",
        role: "assistant",
        content: "今天",
        usage: { input_tokens: 20, output_tokens: 5 },
      },
    }]);
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (sessionId, state, event, extra) => events.push({ sessionId, state, event, extra }));

    monitor.baselineExistingSessions();

    const snapshot = events.find((event) => event.event === "claude:daily_token_snapshot");
    assert.equal(snapshot.state, "idle");
    assert.equal(snapshot.extra.dailyTokenUsage.totalTokens, 25);
    assert.equal(snapshot.extra.display, undefined);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test("ClaudeLogMonitor keeps tool-use assistant steps working, only terminal text is done", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-tooluse-"));
  try {
    const root = path.join(home, ".claude", "projects");
    const file = path.join(root, "-tmp-agentic", "session-agentic.jsonl");

    writeJsonl(file, [
      {
        type: "user",
        sessionId: "session-agentic",
        cwd: "/tmp/agentic",
        message: { role: "user", content: "重构这个文件" },
      },
      // Mid-turn tool call: the agent is still working, NOT done. (Both the
      // content tool_use block and stop_reason="tool_use" mark it.)
      {
        type: "assistant",
        sessionId: "session-agentic",
        cwd: "/tmp/agentic",
        message: {
          role: "assistant",
          stop_reason: "tool_use",
          content: [
            { type: "text", text: "我先看一下文件。" },
            { type: "tool_use", id: "toolu_1", name: "Read", input: { file: "x" } },
          ],
        },
      },
      // Tool result arrives as a user-role line (already maps to working).
      {
        type: "user",
        sessionId: "session-agentic",
        cwd: "/tmp/agentic",
        message: { role: "user", content: [{ type: "tool_result", tool_use_id: "toolu_1", content: "ok" }] },
      },
      // Terminal assistant text (no tool_use): the turn really finished.
      {
        type: "assistant",
        sessionId: "session-agentic",
        cwd: "/tmp/agentic",
        message: {
          role: "assistant",
          stop_reason: "end_turn",
          content: [{ type: "text", text: "重构完成。" }],
        },
      },
    ]);

    const events = [];
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      INITIAL_TAIL_BYTES: 0,
      HEARTBEAT_MS: 3600000,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (sessionId, state, event, extra) => {
      events.push({ sessionId, state, event, extra });
    });

    monitor.pollSessions();

    // The tool-use step must NOT be reported as done — it stays working.
    const toolUse = events.filter((e) => e.event === "claude:tool_use");
    assert.equal(toolUse.length, 1, "tool-use assistant line should emit a working event");
    assert.equal(toolUse[0].state, "working");

    // Only the terminal text assistant line is "done".
    const done = events.filter((e) => e.event === "claude:assistant_message");
    assert.equal(done.length, 1, "only the terminal assistant text should be done");
    assert.equal(done[0].state, "done");

    // Sanity: no event in the whole turn reported state "done" except the terminal one,
    // and the last emitted state is the terminal done.
    assert.equal(events.filter((e) => e.state === "done").length, 1);
    assert.equal(events[events.length - 1].state, "done");
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test("ClaudeLogMonitor baselines old sessions before reading appended turns", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-baseline-"));
  try {
    const root = path.join(home, ".claude", "projects");
    const file = path.join(root, "-tmp-reused", "session-reused.jsonl");

    writeJsonl(file, [
      {
        type: "user",
        sessionId: "session-reused",
        cwd: "/tmp/reused",
        message: { role: "user", content: "之前的旧任务" },
      },
      {
        type: "assistant",
        sessionId: "session-reused",
        cwd: "/tmp/reused",
        message: {
          role: "assistant",
          stop_reason: "end_turn",
          content: [{ type: "text", text: "旧任务已经完成。" }],
        },
      },
    ]);

    const oldTime = new Date(Date.now() - 10_000);
    fs.utimesSync(file, oldTime, oldTime);

    const events = [];
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      INITIAL_TAIL_BYTES: 512,
      NEW_FILE_MAX_AGE_MS: 1000,
      HEARTBEAT_MS: 3600000,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (sessionId, state, event, extra) => {
      events.push({ sessionId, state, event, extra });
    });

    monitor.pollSessions();

    assert.equal(events.length, 0, "old sessions should not replay historical state");
    assert.equal(monitor.tracked.has(file), true, "old sessions should still be tracked from their current size");

    fs.appendFileSync(file, `${JSON.stringify({
      type: "user",
      sessionId: "session-reused",
      cwd: "/tmp/reused",
      message: { role: "user", content: "继续处理这个任务" },
    })}\n`);
    fs.appendFileSync(file, `${JSON.stringify({
      type: "assistant",
      sessionId: "session-reused",
      cwd: "/tmp/reused",
      message: {
        role: "assistant",
        stop_reason: "tool_use",
        content: [
          { type: "text", text: "我先读取上下文。" },
          { type: "tool_use", id: "toolu_2", name: "Read", input: { file: "large.log" } },
        ],
      },
    })}\n`);
    fs.appendFileSync(file, `${JSON.stringify({
      type: "user",
      sessionId: "session-reused",
      cwd: "/tmp/reused",
      message: {
        role: "user",
        content: [{ type: "tool_result", tool_use_id: "toolu_2", content: "x".repeat(4096) }],
      },
    })}\n`);
    fs.appendFileSync(file, `${JSON.stringify({
      type: "assistant",
      sessionId: "session-reused",
      cwd: "/tmp/reused",
      message: {
        role: "assistant",
        stop_reason: "end_turn",
        content: [{ type: "text", text: "继续任务已经完成。" }],
      },
    })}\n`);

    monitor.pollSessions();

    assert.equal(events[0].state, "working");
    assert.equal(events[0].event, "claude:user_message");
    assert.equal(events.some((item) => item.event === "claude:tool_use" && item.state === "working"), true);
    assert.equal(events[events.length - 1].state, "done");
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test("ClaudeLogMonitor process probing does not block poll", async () => {
  const events = [];
  const monitor = new ClaudeLogMonitor({
    PROJECTS_ROOT: "",
    PROCESS_POLL_INTERVAL_MS: 30000,
    HEARTBEAT_MS: 3600000,
  }, (_sessionId, state, event) => {
    events.push({ state, event });
  });
  monitor.pollSessions = () => {};
  monitor.isRunning = () => new Promise((resolve) => setTimeout(() => resolve(true), 50));

  const startedAt = Date.now();
  monitor.poll();
  assert.ok(Date.now() - startedAt < 25, "poll should not await process enumeration");
  assert.equal(monitor.processProbeInFlight, true);

  await new Promise((resolve) => setTimeout(resolve, 80));
  assert.equal(monitor.processProbeInFlight, false);
  assert.deepEqual(events, [{ state: "idle", event: "process.detected" }]);
});

test("ClaudeLogMonitor does not replace real sessions with the process placeholder", () => {
  const events = [];
  const monitor = new ClaudeLogMonitor({
    HEARTBEAT_MS: 1000,
  }, (sessionId, state, event) => {
    events.push({ sessionId, state, event });
  });
  monitor.tracked.set("session.jsonl", {
    sessionId: "real-session",
  });

  monitor.updateRunningState(true);
  monitor.updateRunningState(false);

  assert.deepEqual(events, []);
});

test("ClaudeLogMonitor start baselines existing history before incremental polling", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-start-"));
  try {
    const root = path.join(home, ".claude", "projects");
    const file = path.join(root, "-tmp-start", "session-start.jsonl");
    writeJsonl(file, [{
      type: "assistant",
      sessionId: "session-start",
      message: {
        id: "message-start",
        role: "assistant",
        content: "historical reply",
        usage: { input_tokens: 21, output_tokens: 34 },
      },
    }]);

    const events = [];
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      POLL_INTERVAL_MS: 3600000,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (_sessionId, state, event) => events.push({ state, event }));
    monitor.start();
    monitor.stop();

    assert.equal(events.some((item) => item.event === "claude:assistant_message"), false);
    assert.equal(monitor.tracked.get(file)?.offset, fs.statSync(file).size);
    assert.equal(monitor.tracked.get(file)?.tokenUsage?.totalTokens, 55);
    assert.equal(monitor.tracked.get(file)?.tokenUsage?.lastInputTokens, 21);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test("promptDisplayText keeps the user's words and drops app wrappers", () => {
  const { promptDisplayText } = require("../agents/claude-prompt-text");
  assert.equal(
    promptDisplayText('<pasted_content id="5840">\n设备开机后显示一个配置页面\n</pasted_content>\n按这个需求改'),
    "按这个需求改",
  );
  assert.equal(
    promptDisplayText('<pasted_content id="5840">\n设备开机后显示一个配置页面\n</pasted_content>'),
    "设备开机后显示一个配置页面",
  );
  // A hook prompt is cut at a fixed length and may lose the end tag.
  assert.equal(promptDisplayText('<pasted_content id="1">设备开机后显示'), "设备开机后显示");
  assert.equal(
    promptDisplayText("<system-reminder>\nNote: a file changed\n</system-reminder>\n修复标题"),
    "修复标题",
  );
  assert.equal(
    promptDisplayText("<task-notification><task-id>a1</task-id><summary>done</summary></task-notification>"),
    "",
  );
  assert.equal(
    promptDisplayText("<command-message>compact</command-message>\n<command-name>/compact</command-name>\n<command-args></command-args>"),
    "/compact",
  );
  assert.equal(promptDisplayText("比较 a<b 和 c>d"), "比较 a<b 和 c>d");
});

test("ClaudeLogMonitor titles cards with Claude's session name and shows step text", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-steps-"));
  try {
    const root = path.join(home, ".claude", "projects");
    const file = path.join(root, "-tmp-steps", "session-steps.jsonl");
    const base = { sessionId: "session-steps", cwd: "/tmp/steps" };
    writeJsonl(file, [
      { ...base, type: "user", message: { role: "user", content: '<pasted_content id="5840">\n配置页面需求\n</pasted_content>' } },
      // Each block of a step is its own line; all carry the step's stop_reason.
      { ...base, type: "assistant", message: { id: "m1", role: "assistant", stop_reason: "tool_use", content: [{ type: "thinking", thinking: "", signature: "x" }] } },
      { ...base, type: "assistant", message: { id: "m1", role: "assistant", stop_reason: "tool_use", content: [{ type: "tool_use", id: "t1", name: "Read", input: {} }] } },
      { ...base, type: "user", toolUseResult: {}, message: { role: "user", content: [{ type: "tool_result", tool_use_id: "t1", content: "posted contact id = 42" }] } },
      { type: "custom-title", customTitle: "墨水屏配置页", sessionId: "session-steps" },
      { ...base, type: "user", isMeta: true, message: { role: "user", content: "Base directory for this skill" } },
      { ...base, type: "assistant", message: { id: "m2", role: "assistant", stop_reason: "tool_use", content: [{ type: "text", text: "先看配置页的入口。" }] } },
      { ...base, type: "assistant", message: { id: "m2", role: "assistant", stop_reason: "tool_use", content: [{ type: "tool_use", id: "t2", name: "Bash", input: {} }] } },
      { ...base, type: "user", toolUseResult: {}, message: { role: "user", content: [{ type: "tool_result", tool_use_id: "t2", content: "ok" }] } },
      { ...base, type: "assistant", message: { id: "m3", role: "assistant", stop_reason: "tool_use", content: [{ type: "tool_use", id: "t3", name: "Grep", input: {} }] } },
      { ...base, type: "user", toolUseResult: {}, message: { role: "user", content: [{ type: "tool_result", tool_use_id: "t3", content: "ok" }] } },
      // Claude Desktop records its progress note as a thinking block with text.
      { ...base, type: "assistant", message: { id: "m4", role: "assistant", stop_reason: "tool_use", content: [{ type: "thinking", thinking: "", signature: "x" }] } },
      { ...base, type: "assistant", message: { id: "m4", role: "assistant", stop_reason: "tool_use", content: [{ type: "thinking", thinking: "接着查按钮事件。", signature: "y" }] } },
      { ...base, type: "assistant", message: { id: "m4", role: "assistant", stop_reason: "tool_use", content: [{ type: "tool_use", id: "t4", name: "Grep", input: {} }] } },
      { ...base, type: "assistant", message: { id: "m5", role: "assistant", stop_reason: "end_turn", content: [{ type: "thinking", thinking: "收尾。", signature: "z" }] } },
      { ...base, type: "assistant", message: { id: "m5", role: "assistant", stop_reason: "end_turn", content: [{ type: "text", text: "入口已经改好。" }] } },
    ]);

    const events = [];
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      INITIAL_TAIL_BYTES: 0,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (_sessionId, state, event, extra) => events.push({ state, event, extra }));
    monitor.pollSessions();

    // Identical consecutive cards are only deduplicated within one millisecond.
    const cards = events.map(({ state, event, extra }) => [
      event, state, extra.display.title, extra.display.content, extra.display.step || "",
    ]).filter((card, index, all) => index === 0 || JSON.stringify(card) !== JSON.stringify(all[index - 1]));
    assert.deepEqual(cards, [
      ["claude:user_message", "working", "配置页面需求", "正在思考", ""],
      ["claude:tool_use", "working", "配置页面需求", "正在思考", ""],
      ["claude:tool_use", "working", "配置页面需求", "正在执行 Read", "tool"],
      ["claude:tool_result", "working", "配置页面需求", "正在执行 Read", "tool"],
      ["claude:tool_use", "working", "墨水屏配置页", "先看配置页的入口。", "text"],
      ["claude:tool_result", "working", "墨水屏配置页", "先看配置页的入口。", "text"],
      // A later silent step keeps Claude's last words rather than a bare tool name.
      ["claude:tool_use", "working", "墨水屏配置页", "先看配置页的入口。", "text"],
      ["claude:tool_result", "working", "墨水屏配置页", "先看配置页的入口。", "text"],
      ["claude:tool_use", "working", "墨水屏配置页", "先看配置页的入口。", "text"],
      ["claude:tool_use", "working", "墨水屏配置页", "接着查按钮事件。", "text"],
      // The final answer's thinking line waits for the reply text.
      ["claude:assistant_message", "done", "墨水屏配置页", "入口已经改好。", ""],
    ]);
    const last = events[events.length - 1].extra;
    assert.equal(last.sessionTitleExplicit, true);
    assert.equal(last.messages.lastUser, "配置页面需求");
    assert.equal(last.messages.userMessageCount, 1);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test("ClaudeLogMonitor joining a turn midway never titles the card with tool output", () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "claude-log-monitor-join-"));
  try {
    const root = path.join(home, ".claude", "projects");
    const file = path.join(root, "-tmp-join", "session-join.jsonl");
    const base = { sessionId: "session-join", cwd: "/tmp/join" };
    writeJsonl(file, [
      { ...base, type: "user", toolUseResult: {}, message: { role: "user", content: [{ type: "tool_result", tool_use_id: "t1", content: "posted contact id = 42" }] } },
      { ...base, type: "user", message: { role: "user", content: "下一步做什么" } },
    ]);

    const events = [];
    const monitor = new ClaudeLogMonitor({
      PROJECTS_ROOT: root,
      INITIAL_TAIL_BYTES: 0,
      PROCESS_NAMES_UNIX: [],
      PROCESS_NAMES_WIN: [],
    }, (_sessionId, state, event, extra) => events.push({ state, event, extra }));
    monitor.pollSessions();

    assert.equal(events[0].event, "claude:tool_result");
    assert.equal(events[0].extra.display.title, "Claude 会话");
    assert.equal(events[0].extra.display.titleFallback, true);
    assert.equal(events[0].extra.messages.lastUser, "");
    // The placeholder is not kept: the next real prompt names the session.
    assert.equal(events[1].extra.display.title, "下一步做什么");
    assert.equal(events[1].extra.display.titleFallback, undefined);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});
