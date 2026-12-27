(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const DEMO_KEYWORDS = ["B2B 内容营销", "内容营销策略", "线索转化"];
  const VIEWS = ["issues", "brief", "plan"];
  const VIEW_NOTES = {
    issues: "P0 → P1 → P2 · 点击问题卡可复制建议文案",
    brief: "建议文案可单独复制 · 发布前请核对事实",
    plan: "按周切换查看 · CSV 包含全部四周任务",
  };
  const STATUS_LABELS = { pass: "通过", warn: "需改进", fail: "未通过", na: "不适用" };
  const SOURCE_LABELS = { url: "URL 抓取", html: "粘贴 HTML", demo: "演示样本" };
  const SCHEMA_STATUS_LABELS = { present: "已具备", partial: "可补强", missing: "建议补充" };
  const ICONS = {
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/>',
    download: '<path d="M12 3v12m0 0l-4-4m4 4l4-4M4 20h16"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4-6 8-6s7 2 8 6"/>',
    check: '<path d="M5 12.5l4.2 4L19 7"/>',
    spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/><path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z"/>',
  };

  const state = {
    sourceTab: "url",
    loading: false,
    report: null,
    activeTab: "issues",
    selectedWeek: 1,
    toastTimer: null,
  };

  const $ = (id) => document.getElementById(id);
  const reducedMotion = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ------------------------------------------------------------------ DOM

  function appendChild(parent, child) {
    if (child === null || child === undefined || child === false || child === true) return;
    if (Array.isArray(child)) {
      child.forEach((item) => appendChild(parent, item));
      return;
    }
    if (child instanceof Node) {
      parent.appendChild(child);
    } else {
      parent.appendChild(document.createTextNode(String(child)));
    }
  }

  function h(tag, props, ...children) {
    const el = document.createElement(tag);
    if (props) {
      if (tag === "button" && !("type" in props)) el.setAttribute("type", "button");
      for (const [key, value] of Object.entries(props)) {
        if (value === null || value === undefined || value === false) continue;
        if (key === "class") el.className = value;
        else if (key === "text") el.textContent = value;
        else if (key === "onClick" && typeof value === "function") el.addEventListener("click", value);
        else if (key === "onKeydown" && typeof value === "function") el.addEventListener("keydown", value);
        else if (key === "onSubmit" && typeof value === "function") el.addEventListener("submit", value);
        else if (value === true) el.setAttribute(key, "");
        else el.setAttribute(key, String(value));
      }
    }
    children.forEach((child) => appendChild(el, child));
    return el;
  }

  function icon(name, className = "ui-icon") {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", className);
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.innerHTML = ICONS[name] || "";
    return svg;
  }

  // --------------------------------------------------------------- helpers

  function fmtNumber(value) {
    return new Intl.NumberFormat("zh-CN").format(Number(value) || 0);
  }

  function fmtBytes(bytes) {
    if (bytes === null || bytes === undefined) return "";
    const n = Number(bytes);
    if (!Number.isFinite(n)) return "";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / 1024 / 1024).toFixed(2)} MB`;
  }

  function fmtMinutes(minutes) {
    const n = Number(minutes) || 0;
    if (n < 60) return `${n} 分钟`;
    const hours = Math.floor(n / 60);
    const rest = n % 60;
    return rest ? `${hours} 小时 ${rest} 分钟` : `${hours} 小时`;
  }

  function catClass(score) {
    if (score >= 90) return "cat-strong";
    if (score >= 70) return "cat-good";
    if (score >= 50) return "cat-mid";
    return "cat-weak";
  }

  function slugify(text) {
    return String(text || "")
      .normalize("NFKC")
      .replace(/[\\/:*?"<>|]+/g, " ")
      .replace(/\s+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 42) || "report";
  }

  function reportSlug(report) {
    if (report.source && report.source.type === "demo") return "demo";
    const urlValue = (report.source && (report.source.base_url || report.source.final_url)) || "";
    if (urlValue) {
      try {
        const u = new URL(urlValue);
        const last = u.pathname.split("/").filter(Boolean).pop();
        if (last) return slugify(decodeURIComponent(last));
        return slugify(u.hostname.replace(/^www\./, ""));
      } catch (error) {
        // Fall through to the page title.
      }
    }
    return slugify((report.facts && report.facts.page && report.facts.page.title) || "report");
  }

  function showToast(message) {
    const toast = $("toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("is-visible");
    window.clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 2400);
  }

  async function copyText(text, successMessage) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        area.style.pointerEvents = "none";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand("copy");
        area.remove();
        if (!ok) throw new Error("copy command failed");
      }
      showToast(successMessage || "已复制到剪贴板");
    } catch (error) {
      showToast("复制失败，请展开文本后手动选择复制");
    }
  }

  function downloadText(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    showToast(`已下载 ${filename}`);
  }

  function downloadReportMarkdown(report) {
    downloadText(`ranklens-${reportSlug(report)}-report.md`, report.exports.report_markdown, "text/markdown;charset=utf-8");
  }

  function downloadPlanCsv(report) {
    downloadText(`ranklens-${reportSlug(report)}-plan.csv`, report.exports.plan_csv, "text/csv;charset=utf-8");
  }

  function downloadPlanMarkdown(report) {
    downloadText(`ranklens-${reportSlug(report)}-plan.md`, report.exports.plan_markdown, "text/markdown;charset=utf-8");
  }

  function parseKeywords(value) {
    const seen = new Set();
    const result = [];
    String(value || "")
      .split(/[,，;；\n\r]+/)
      .map((item) => item.replace(/\s+/g, " ").trim())
      .forEach((item) => {
        if (!item) return;
        const key = item.toLowerCase();
        if (seen.has(key)) return;
        seen.add(key);
        result.push(item);
      });
    return result;
  }

  // ------------------------------------------------------------- form state

  function showFormError(message) {
    const box = $("formError");
    box.textContent = message;
    box.hidden = false;
  }

  function clearFormError() {
    const box = $("formError");
    box.textContent = "";
    box.hidden = true;
  }

  function setBusy(busy, activeButton) {
    state.loading = busy;
    const auditBtn = $("auditBtn");
    const demoBtn = $("demoBtn");
    const topDemoBtn = $("topDemoBtn");
    const auditLabel = auditBtn.querySelector(".btn-label");
    const demoLabel = $("demoBtnLabel");
    auditBtn.disabled = busy;
    demoBtn.disabled = busy;
    topDemoBtn.disabled = busy;
    auditBtn.classList.toggle("is-loading", busy && activeButton === "audit");
    demoBtn.classList.toggle("is-loading", busy && activeButton === "demo");
    if (auditLabel) {
      if (busy && activeButton === "audit") {
        auditLabel.textContent = state.sourceTab === "url" ? "正在抓取并审计…" : "正在解析并生成…";
      } else {
        auditLabel.textContent = "开始审计";
      }
    }
    if (demoLabel) {
      demoLabel.textContent = busy && activeButton === "demo" ? "正在加载演示…" : "加载演示页面";
    }
  }

  function selectSourceTab(tab, options = {}) {
    if (tab !== "url" && tab !== "html") return;
    state.sourceTab = tab;
    document.querySelectorAll(".source-tab").forEach((button) => {
      const active = button.getAttribute("data-source-tab") === tab;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
      button.setAttribute("tabindex", active ? "0" : "-1");
    });
    $("panel-url").hidden = tab !== "url";
    $("panel-html").hidden = tab !== "html";
    clearFormError();
    if (options.focus) {
      const target = tab === "url" ? $("tab-url") : $("tab-html");
      if (target) target.focus();
    }
  }

  async function requestAnalysis(payload) {
    let response;
    try {
      response = await fetch("/api/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    } catch (error) {
      throw new Error("无法连接本地 RankLens 服务，请确认启动窗口仍在运行，然后重试。");
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      throw new Error(`本地服务返回了无法解析的响应（HTTP ${response.status}）。`);
    }
    if (!response.ok) {
      const apiError = data && data.error ? data.error : null;
      const err = new Error(apiError && apiError.message ? apiError.message : `审计失败（HTTP ${response.status}）。`);
      err.code = apiError && apiError.code ? apiError.code : "http_error";
      throw err;
    }
    return data;
  }

  function scrollToResults(smooth) {
    const target = $("results");
    if (!target || target.hidden) return;
    window.requestAnimationFrame(() => {
      target.scrollIntoView({ behavior: smooth && !reducedMotion() ? "smooth" : "auto", block: "start" });
    });
  }

  async function runAnalysis(payload, options = {}) {
    if (state.loading) return;
    clearFormError();
    const activeButton = options.button || "audit";
    setBusy(true, activeButton);
    try {
      const report = await requestAnalysis(payload);
      state.report = report;
      state.selectedWeek = 1;
      state.activeTab = VIEWS.includes(options.view) ? options.view : "issues";
      document.body.classList.add("has-results");
      $("results").hidden = false;
      renderReport(report);
      scrollToResults(!options.auto);
      if (!options.auto) {
        showToast("审计完成：内容简报与 30 天行动计划已生成");
        const title = $("reportTitle");
        if (title) window.setTimeout(() => title.focus({ preventScroll: true }), 450);
      }
    } catch (error) {
      showFormError(error && error.message ? error.message : "审计失败，请稍后重试。");
      if (state.report) {
        const form = $("audit-form");
        if (form) form.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "center" });
      } else {
        $("results").hidden = true;
        document.body.classList.remove("has-results");
      }
      const box = $("formError");
      if (box && activeButton === "audit") box.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "nearest" });
    } finally {
      setBusy(false, activeButton);
    }
  }

  function runDemo(options = {}) {
    if (state.loading) return;
    const keywordsInput = $("keywordsInput");
    if (keywordsInput) keywordsInput.value = DEMO_KEYWORDS.join(", ");
    runAnalysis(
      { mode: "demo", keywords: DEMO_KEYWORDS.slice() },
      { button: "demo", view: options.view || "issues", auto: Boolean(options.auto) }
    );
  }

  // ------------------------------------------------------------ report shell

  function sourceLabel(type) {
    return SOURCE_LABELS[type] || type || "页面";
  }

  function reportDisplayTitle(report) {
    const pageTitle = report.facts && report.facts.page && report.facts.page.title;
    return pageTitle || (report.source && report.source.label) || "未命名页面";
  }

  function renderHeader(report) {
    const source = report.source || {};
    const brief = report.brief;
    const page = report.facts.page;
    const sourceLine = [];

    if (source.type === "url") {
      if (source.status) sourceLine.push(`HTTP ${source.status}`);
      if (source.content_type) sourceLine.push(source.content_type);
      if (source.bytes !== null && source.bytes !== undefined) sourceLine.push(`${fmtBytes(source.bytes)} HTML`);
      if (source.redirects) sourceLine.push(`${source.redirects} 次重定向`);
    } else if (source.type === "html") {
      sourceLine.push("粘贴的 HTML");
      if (source.bytes !== null && source.bytes !== undefined) sourceLine.push(`${fmtBytes(source.bytes)} 源码`);
      if (!source.base_url) sourceLine.push("未提供原始 URL");
    } else {
      sourceLine.push("内置虚构演示样本");
      sourceLine.push("品牌、作者与数据均为虚构");
    }

    const pageUrl = source.final_url || source.base_url || "";
    const heading = h(
      "div",
      { class: "report-heading" },
      h(
        "div",
        { class: "report-kicker-row" },
        h("p", { class: "report-kicker" }, "AUDIT REPORT / 审计结果"),
        h("span", { class: `source-chip${source.type === "demo" ? " is-demo" : ""}` }, sourceLabel(source.type))
      ),
      h("h2", { class: "report-title", id: "reportTitle", tabindex: "-1" }, reportDisplayTitle(report)),
      h(
        "p",
        { class: "report-source-line" },
        ...sourceLine.flatMap((item, index) => (index ? [h("span", { class: "sep", "aria-hidden": "true" }, "·"), item] : [item])),
        ...(pageUrl
          ? [
              h("span", { class: "sep", "aria-hidden": "true" }, "·"),
              h("span", { class: "report-url" }, pageUrl),
            ]
          : [])
      ),
      renderKeywordChips(brief)
    );

    const actions = h(
      "div",
      { class: "report-actions", "aria-label": "报告操作" },
      h(
        "button",
        { class: "btn btn-sm btn-ghost", type: "button", onClick: () => copyText(report.exports.summary_text, "审计摘要已复制") },
        icon("copy"),
        "复制摘要"
      ),
      h(
        "button",
        { class: "btn btn-sm btn-solid", type: "button", onClick: () => downloadReportMarkdown(report) },
        icon("download"),
        "下载报告 .md"
      ),
      h(
        "button",
        { class: "btn btn-sm btn-ghost", type: "button", onClick: () => downloadPlanCsv(report) },
        icon("download"),
        "下载计划 .csv"
      )
    );

    $("reportHeader").replaceChildren(h("header", { class: "report-header" }, heading, actions));
  }

  function renderKeywordChips(brief) {
    if (brief.keyword_source === "user" && brief.keyword_list && brief.keyword_list.length) {
      return h(
        "div",
        { class: "keyword-chips", "aria-label": "目标关键词" },
        h("span", { class: "keyword-chips-label" }, "目标关键词"),
        brief.keyword_list.map((keyword, index) =>
          h("span", { class: `keyword-chip${index === 0 ? " is-primary" : ""}` }, keyword)
        )
      );
    }
    return h(
      "div",
      { class: "keyword-chips", "aria-label": "推断主关键词" },
      h("span", { class: "keyword-chips-label" }, "未提供关键词"),
      h("span", { class: "keyword-chip is-inferred" }, `推断主关键词：${brief.focus_keyword}`),
      h("span", { class: "keyword-chips-label" }, "填写关键词后重新审计可获得完整覆盖检查")
    );
  }

  function makeScoreRing(score) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 184 184");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const radius = 76;
    const circumference = 2 * Math.PI * radius;
    const clamped = Math.max(0, Math.min(100, Number(score) || 0));
    const track = document.createElementNS(SVG_NS, "circle");
    track.setAttribute("class", "ring-track");
    track.setAttribute("cx", "92");
    track.setAttribute("cy", "92");
    track.setAttribute("r", String(radius));
    const value = document.createElementNS(SVG_NS, "circle");
    value.setAttribute("class", "ring-value");
    value.setAttribute("cx", "92");
    value.setAttribute("cy", "92");
    value.setAttribute("r", String(radius));
    value.setAttribute("stroke-dasharray", circumference.toFixed(2));
    value.setAttribute("stroke-dashoffset", (circumference * (1 - clamped / 100)).toFixed(2));
    value.setAttribute("transform", "rotate(-90 92 92)");
    svg.appendChild(track);
    svg.appendChild(value);
    return svg;
  }

  function renderOverview(report) {
    const summary = report.summary;
    const counts = summary.counts;
    const ring = h(
      "div",
      { class: "score-ring", role: "img", "aria-label": `综合得分 ${summary.score} / 100` },
      makeScoreRing(summary.score),
      h(
        "div",
        { class: "score-center" },
        h("span", { class: "score-number" }, String(summary.score)),
        h("span", { class: "score-outof" }, "/ 100")
      )
    );

    const scoreCard = h(
      "section",
      { class: "score-card", "aria-label": "综合得分" },
      h(
        "div",
        { class: "score-topline" },
        h("p", { class: "eyebrow-light" }, "OVERALL SCORE / 综合得分"),
        h("span", { class: "score-basis" }, `按适用项计分 · ${summary.earned} / ${summary.applicable_points}`)
      ),
      h(
        "div",
        { class: "score-main" },
        ring,
        h(
          "div",
          { class: "score-copy" },
          h("span", { class: "score-grade" }, h("span", { class: "grade-letter" }, summary.grade), `${summary.grade_label}`),
          h("h3", {}, summary.headline),
          h("p", { class: "top-fix" }, summary.top_fix ? ["最优先修复：", h("strong", {}, summary.top_fix)] : "本次未发现需要修复的问题，可按计划进行人工复核与监测。")
        )
      ),
      h(
        "div",
        { class: "score-counts", "aria-label": "检查状态统计" },
        h("span", { class: "score-count is-pass" }, h("b", {}, counts.passed), "通过"),
        h("span", { class: "score-count is-warn" }, h("b", {}, counts.warned), "需改进"),
        h("span", { class: "score-count is-fail" }, h("b", {}, counts.failed), "未通过"),
        h("span", { class: "score-count is-na" }, h("b", {}, counts.not_applicable), "不适用"),
        h("span", { class: "score-count" }, h("b", {}, counts.issues_total), "待处理问题")
      )
    );

    const categoryRows = report.categories.map((category) =>
      h(
        "div",
        { class: "category-row" },
        h(
          "div",
          { class: "category-name", title: category.blurb || "" },
          h("strong", {}, category.label),
          h(
            "span",
            {},
            category.applicable_points > 0
              ? `名义权重 ${category.weight} · ${category.earned}/${category.applicable_points} 分`
              : `名义权重 ${category.weight} · 本次不适用`
          )
        ),
        h("progress", {
          class: `cat-progress ${catClass(category.score)}`,
          max: "100",
          value: String(category.score),
          "aria-label": `${category.label} 得分 ${category.score} / 100`,
        }),
        h("div", { class: "category-score" }, h("strong", {}, String(category.score)), h("span", {}, "/100"))
      )
    );

    const categoryCard = h(
      "section",
      { class: "category-card", "aria-label": "分类得分" },
      h(
        "div",
        { class: "card-head" },
        h("h3", {}, "七个维度，逐项可查"),
        h("p", { class: "card-head-note" }, "条形为适用项的得分率。名义权重合计 100；不适用项从分母剔除。")
      ),
      h("div", { class: "category-list" }, categoryRows)
    );

    $("reportOverview").replaceChildren(h("div", { class: "overview-grid" }, scoreCard, categoryCard));
  }

  function renderTabs(report) {
    const labels = {
      issues: ["审计发现", report.issues.length],
      brief: ["内容简报", null],
      plan: ["30 天计划", report.plan.task_count],
    };
    const buttons = VIEWS.map((view) => {
      const active = state.activeTab === view;
      return h(
        "button",
        {
          class: `view-tab${active ? " is-active" : ""}`,
          type: "button",
          role: "tab",
          id: `tab-${view}`,
          "data-view": view,
          "aria-selected": active ? "true" : "false",
          "aria-controls": `panel-${view}`,
          tabindex: active ? "0" : "-1",
          onClick: () => selectView(view),
          onKeydown: (event) => handleTabKey(event, view),
        },
        labels[view][0],
        labels[view][1] !== null ? h("span", { class: "view-tab-count" }, String(labels[view][1])) : null
      );
    });
    $("reportTabs").replaceChildren(
      h(
        "div",
        { class: "report-tabs-bar" },
        h("div", { class: "view-tabs", role: "tablist", "aria-label": "报告视图" }, buttons),
        h("div", { class: "view-tabs-note", id: "viewTabsNote" }, VIEW_NOTES[state.activeTab] || "")
      )
    );
  }

  function handleTabKey(event, current) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    let next = current;
    if (event.key === "ArrowRight") next = VIEWS[(VIEWS.indexOf(current) + 1) % VIEWS.length];
    if (event.key === "ArrowLeft") next = VIEWS[(VIEWS.indexOf(current) - 1 + VIEWS.length) % VIEWS.length];
    if (event.key === "Home") next = VIEWS[0];
    if (event.key === "End") next = VIEWS[VIEWS.length - 1];
    selectView(next);
    const button = document.querySelector(`.view-tab[data-view="${next}"]`);
    if (button) button.focus({ preventScroll: true });
  }

  function updateTabState() {
    document.querySelectorAll(".view-tab").forEach((button) => {
      const active = button.getAttribute("data-view") === state.activeTab;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
      button.setAttribute("tabindex", active ? "0" : "-1");
    });
    const note = $("viewTabsNote");
    if (note) note.textContent = VIEW_NOTES[state.activeTab] || "";
  }

  function selectView(view) {
    if (!state.report || !VIEWS.includes(view)) return;
    state.activeTab = view;
    updateTabState();
    renderActivePanel();
  }

  function renderActivePanel(options = {}) {
    const report = state.report;
    if (!report) return;
    let panel;
    if (state.activeTab === "issues") panel = renderAuditPanel(report);
    else if (state.activeTab === "brief") panel = renderBriefPanel(report);
    else panel = renderPlanPanel(report);
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("id", `panel-${state.activeTab}`);
    panel.setAttribute("aria-labelledby", `tab-${state.activeTab}`);
    $("reportPanels").replaceChildren(panel);
    if (options.focusWeek) {
      const button = document.querySelector(`.plan-week[data-week="${options.focusWeek}"]`);
      if (button) button.focus({ preventScroll: true });
    }
  }

  function renderReport(report) {
    renderHeader(report);
    renderOverview(report);
    renderTabs(report);
    renderActivePanel();
  }

  // ------------------------------------------------------------- audit view

  function codeBlock(text, options = {}) {
    const label = options.label || "SUGGESTED COPY";
    const light = Boolean(options.light);
    return h(
      "div",
      { class: `code-block${light ? " is-light" : ""}` },
      h(
        "div",
        { class: "code-toolbar" },
        h("span", {}, label),
        h(
          "button",
          { class: "code-copy", type: "button", onClick: () => copyText(text, options.toast || "已复制到剪贴板") },
          icon("copy"),
          "复制"
        )
      ),
      h("pre", { tabindex: "0" }, text)
    );
  }

  function priorityBadge(priority) {
    return h("span", { class: `priority-badge prio-${priority}` }, priority);
  }

  function renderIssue(issue) {
    const head = h(
      "div",
      { class: "issue-head" },
      h(
        "div",
        { class: "issue-head-main" },
        priorityBadge(issue.priority),
        h("span", { class: "issue-category" }, `${issue.category_label} · ${STATUS_LABELS[issue.status] || issue.status}`),
        h("h4", { class: "issue-title" }, issue.title)
      ),
      h("span", { class: "issue-loss" }, `-${issue.points_lost} 分`)
    );
    const body = h(
      "div",
      { class: "issue-body" },
      h(
        "div",
        { class: "issue-col" },
        h("p", { class: "issue-label" }, "EVIDENCE / 事实依据"),
        h("ul", { class: "issue-evidence" }, issue.evidence.map((item) => h("li", {}, item))),
        h("p", { class: "issue-why" }, issue.why)
      ),
      h(
        "div",
        { class: "issue-col" },
        h("p", { class: "issue-label" }, "ACTION / 建议改法"),
        h("p", { class: "issue-fix" }, issue.fix),
        h("p", { class: "issue-acceptance" }, h("strong", {}, "验收："), issue.acceptance)
      )
    );
    const article = h("article", { class: "issue", id: `issue-${issue.id}` }, head, body);
    if (issue.suggested_copy) {
      article.appendChild(
        h(
          "div",
          { class: "issue-copy" },
          h(
            "details",
            { class: "copy-details" },
            h("summary", {}, "查看建议文案 / 可复制片段"),
            h(
              "div",
              { class: "copy-details-body" },
              h("p", { class: "copy-note" }, issue.copy_note || "建议文案不是页面原文；复制前请核对事实并按实际语气修改。"),
              codeBlock(issue.suggested_copy, { label: "SUGGESTED COPY / 建议文案" })
            )
          )
        )
      );
    }
    return article;
  }

  function markCell(present, label) {
    return h(
      "span",
      { class: present ? "kw-yes" : "kw-no", "aria-label": present ? `${label}：包含` : `${label}：未包含`, title: present ? "包含" : "未包含" },
      present ? "✓" : "—"
    );
  }

  function renderKeywordCard(facts) {
    const stats = facts.keywords || [];
    let content;
    if (!stats.length) {
      content = h("p", { class: "inline-empty" }, "未提供目标关键词。请在上方输入 1–3 个真实关键词后重新审计；当前关键词相关检查按“不适用”处理，不计入综合得分。");
    } else {
      content = h(
        "div",
        { class: "table-scroll" },
        h(
          "table",
          { class: "keyword-table" },
          h(
            "thead",
            {},
            h(
              "tr",
              {},
              h("th", { scope: "col" }, "关键词"),
              h("th", { scope: "col" }, "标题"),
              h("th", { scope: "col" }, "摘要"),
              h("th", { scope: "col" }, "H1"),
              h("th", { scope: "col" }, "正文次数"),
              h("th", { scope: "col" }, "观察密度")
            )
          ),
          h(
            "tbody",
            {},
            stats.map((item, index) =>
              h(
                "tr",
                {},
                h(
                  "td",
                  {},
                  h("span", { class: "kw-name" }, item.keyword),
                  h("span", { class: "kw-sub" }, index === 0 ? "主关键词" : "辅助关键词")
                ),
                h("td", {}, markCell(item.in_title, "标题")),
                h("td", {}, markCell(item.in_meta, "摘要")),
                h("td", {}, markCell(item.in_h1, "H1")),
                h("td", {}, h("span", { class: "kw-num" }, String(item.body_count))),
                h("td", {}, h("span", { class: "kw-num" }, `${item.density_percent}%`))
              )
            )
          )
        )
      );
    }
    const card = h(
      "section",
      { class: "sub-card" },
      h(
        "div",
        { class: "sub-card-head" },
        h("div", {}, h("h3", {}, "关键词覆盖"), h("p", {}, "主关键词参与标题、H1、摘要与正文的计分检查；其余词进入覆盖矩阵。")),
        h("span", { class: "sub-card-tag" }, stats.length ? `${stats.length} 个关键词` : "未提供")
      ),
      content,
      stats.length
        ? h("p", { class: "keyword-footnote" }, "密度 = 出现次数 × 关键词内容单位数 ÷ 正文内容单位数；中文按字、拉丁及其他文字按词计。仅为透明观察指标，不是排名公式。")
        : null
    );
    return card;
  }

  function renderFactsCard(facts) {
    const page = facts.page;
    const counts = page.heading_counts || {};
    const schemaTypes = (facts.structured_data && facts.structured_data.types) || [];
    const images = facts.images || {};
    const imageText = images.total ? `${images.nonempty_alt || 0} / ${images.total} 张有非空 alt` : "页面无 <img>";
    const headingText = `H1 × ${counts.h1 || 0} · H2 × ${counts.h2 || 0} · H3 × ${counts.h3 || 0}`;
    const factsList = h(
      "dl",
      { class: "fact-list" },
      h("dt", {}, "页面标题"),
      h("dd", {}, page.title || "未发现 <title>"),
      h("dt", {}, "主内容范围"),
      h("dd", {}, `${page.main_scope} 容器`),
      h("dt", {}, "正文内容单位"),
      h("dd", {}, h("strong", {}, fmtNumber(page.word_count)), "（中文按字、拉丁及其他文字按词）"),
      h("dt", {}, "标题结构"),
      h("dd", {}, headingText),
      h("dt", {}, "可读性代理"),
      h("dd", {}, h("strong", {}, `${page.readability.score} / 100`), `，平均句长 ${page.readability.average_sentence_units} 单位`),
      h("dt", {}, "JSON-LD 类型"),
      h("dd", {}, schemaTypes.length ? schemaTypes.join("、") : "未检测到可解析类型"),
      h("dt", {}, "图片 alt"),
      h("dd", {}, imageText),
      h("dt", {}, "语言 / canonical"),
      h("dd", {}, `${page.html_lang || "未声明 lang"} · ${page.canonical ? "canonical 指向绝对 URL" : "未发现 canonical"}`)
    );
    return h(
      "section",
      { class: "sub-card" },
      h(
        "div",
        { class: "sub-card-head" },
        h("div", {}, h("h3", {}, "页面速览"), h("p", {}, "全部来自已返回 HTML 的抽取结果；未执行 JavaScript，不等待懒加载。")),
        h("span", { class: "sub-card-tag" }, "OBSERVED FACTS")
      ),
      factsList
    );
  }

  function renderCheckRow(check) {
    const evidence = h("div", { class: "check-evidence" }, check.evidence.map((item) => h("p", {}, item)));
    if (check.status === "warn" || check.status === "fail") {
      evidence.appendChild(h("p", { class: "check-rec" }, `改法：${check.recommendation}`));
    }
    const points = check.status === "na" ? "不适用" : `${check.points} / ${check.max_points}`;
    return h(
      "li",
      { class: "check-row" },
      h("span", { class: `check-status status-${check.status}` }, STATUS_LABELS[check.status] || check.status),
      h("span", { class: "check-title" }, check.title),
      h("span", { class: "check-points" }, points),
      evidence
    );
  }

  function renderChecks(report) {
    const summary = report.summary;
    const counts = summary.counts;
    const summaryCounts = h(
      "span",
      { class: "checks-summary-counts" },
      h("span", { class: "summary-mini is-pass" }, `通过 ${counts.passed}`),
      h("span", { class: "summary-mini is-warn" }, `需改进 ${counts.warned}`),
      h("span", { class: "summary-mini is-fail" }, `未通过 ${counts.failed}`),
      counts.not_applicable ? h("span", { class: "summary-mini" }, `不适用 ${counts.not_applicable}`) : null
    );
    const body = h("div", { class: "checks-body" });
    report.categories.forEach((category) => {
      const rows = report.checks.filter((check) => check.category === category.id);
      if (!rows.length) return;
      body.appendChild(
        h(
          "section",
          { class: "check-group" },
          h(
            "div",
            { class: "check-group-head" },
            h("h4", {}, category.label),
            h("span", {}, category.applicable_points > 0 ? `${category.earned} / ${category.applicable_points} 分` : "本次不适用")
          ),
          h("ul", { class: "check-list" }, rows.map((check) => renderCheckRow(check)))
        )
      );
    });
    return h(
      "details",
      { class: "checks-details", id: "all-checks" },
      h(
        "summary",
        {},
        h("span", { class: "checks-summary-left" }, h("span", { class: "checks-plus", "aria-hidden": "true" }, "+"), `全部 ${counts.checks_total} 项检查与证据`),
        summaryCounts
      ),
      body
    );
  }

  function renderAuditPanel(report) {
    const summary = report.summary;
    const counts = summary.counts;
    const panel = h("div", { class: "panel audit-panel" });
    panel.appendChild(
      h(
        "div",
        { class: "priority-legend", "aria-label": "问题优先级图例" },
        priorityBadge("P0"),
        h("span", { class: "prio-note" }, `${counts.P0} 项 · 立即处理`),
        priorityBadge("P1"),
        h("span", { class: "prio-note" }, `${counts.P1} 项 · 本周处理`),
        priorityBadge("P2"),
        h("span", { class: "prio-note" }, `${counts.P2} 项 · 排期优化`)
      )
    );
    if (!report.issues.length) {
      panel.appendChild(
        h(
          "div",
          { class: "empty-success" },
          h("span", { class: "empty-success-mark", "aria-hidden": "true" }, "✓"),
          h(
            "div",
            {},
            h("h4", {}, "本次审计没有待修复的未通过项或需改进项"),
            h("p", {}, "这表示在当前可见 HTML 与给定关键词下，30 项检查均已通过或不适用。仍建议完成 30 天计划中的人工复核、抓取提交与可见性基线。")
          )
        )
      );
    } else {
      panel.appendChild(
        h(
          "div",
          {},
          h(
            "div",
            { class: "section-heading" },
            h("h3", {}, "优先修复清单"),
            h("p", {}, "按 P0 → P1 → P2 排列；每张卡都附有页面证据、改法与验收标准。")
          ),
          h("div", { class: "issue-list" }, report.issues.map((issue) => renderIssue(issue)))
        )
      );
    }
    panel.appendChild(h("div", { class: "audit-subgrid" }, renderKeywordCard(report.facts), renderFactsCard(report.facts)));
    panel.appendChild(renderChecks(report));
    return panel;
  }

  // ------------------------------------------------------------- brief view

  function briefLead(report) {
    const brief = report.brief;
    const fixes = brief.prioritized_fixes || [];
    const fixButtons = fixes.length
      ? fixes.map((issue) =>
          h(
            "button",
            { class: "fix-jump", type: "button", onClick: () => jumpToIssue(issue.id), title: `跳到审计发现：${issue.title}` },
            priorityBadge(issue.priority),
            h("span", { class: "fix-jump-text" }, issue.title)
          )
        )
      : [h("span", { class: "prio-note" }, "本次没有待修复项，可直接进入人工复核与发布检查。")];
    return h(
      "section",
      { class: "brief-lead" },
      h(
        "div",
        { class: "brief-lead-main" },
        h("p", { class: "eyebrow" }, "CONTENT BRIEF / 内容简报"),
        h("h3", {}, "标题、结构、问答与 Schema，一页收齐。"),
        h("p", {}, brief.generation_note),
        h("div", { class: "brief-fixes" }, h("span", { class: "brief-fixes-label" }, "优先修复："), fixButtons)
      ),
      h(
        "div",
        { class: "focus-chip", title: brief.keyword_source === "user" ? "来自你的关键词输入" : "未提供关键词，由现有标题/H1推断" },
        h("span", {}, "FOCUS KEYWORD"),
        h("strong", {}, brief.focus_keyword),
        h("span", {}, brief.keyword_source === "user" ? "用户提供" : "推断 · 需确认")
      )
    );
  }

  function jumpToIssue(issueId) {
    if (!state.report) return;
    state.activeTab = "issues";
    updateTabState();
    renderActivePanel();
    window.requestAnimationFrame(() => {
      const target = document.getElementById(`issue-${issueId}`);
      if (!target) return;
      target.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "center" });
      target.classList.add("is-flash");
      window.setTimeout(() => target.classList.remove("is-flash"), 1600);
    });
  }

  function briefCard(title, subtitle, copyValue, copyLabel, children) {
    const head = h(
      "div",
      { class: "brief-card-head" },
      h("div", {}, h("h3", {}, title), subtitle ? h("p", {}, subtitle) : null),
      copyValue
        ? h(
            "button",
            { class: "copy-inline", type: "button", onClick: () => copyText(copyValue, `${copyLabel || "内容"}已复制`) },
            icon("copy"),
            "复制"
          )
        : null
    );
    return h("section", { class: "brief-card" }, head, children);
  }

  function serpPreview(brief, report) {
    const urlValue = report.source.base_url || report.source.final_url || "";
    let display = "your-domain.example › this-page";
    if (urlValue) {
      try {
        const u = new URL(urlValue);
        const parts = [u.hostname.replace(/^www\./, ""), ...u.pathname.split("/").filter(Boolean).map((part) => decodeURIComponent(part))];
        display = parts.join(" › ");
      } catch (error) {
        display = urlValue;
      }
    }
    return h(
      "div",
      { class: "serp-preview", "aria-label": "搜索结果样式预览" },
      h("p", { class: "serp-url" }, h("span", { class: "serp-fav", "aria-hidden": "true" }, "R"), display),
      h("p", { class: "serp-title" }, brief.suggested_title),
      h("p", { class: "serp-desc" }, brief.suggested_meta_description),
      h("p", { class: "serp-note" }, "SEARCH PREVIEW · 样式模拟，非 Google 实际截图；截断以真实像素为准")
    );
  }

  function renderTitleCard(report) {
    const brief = report.brief;
    const options = brief.title_options || [];
    let content;
    if (!options.length) {
      content = h("p", { class: "copy-value" }, brief.suggested_title);
    } else {
      content = h(
        "ol",
        { class: "title-option-list" },
        options.map((option, index) =>
          h(
            "li",
            { class: `title-option${option.recommended ? " is-recommended" : ""}` },
            h("span", { class: "option-index" }, String(index + 1)),
            h(
              "div",
              {},
              h("div", { class: "option-body-text" }, option.text),
              h(
                "div",
                { class: "option-meta" },
                h("span", {}, `显示宽度 ${option.display_width}`),
                h("span", {}, option.has_keyword ? "含主关键词" : "未含主关键词"),
                option.recommended ? h("span", {}, "推荐") : null
              ),
              h("div", { class: "option-rationale" }, option.rationale)
            )
          )
        )
      );
    }
    return briefCard(
      "建议标题",
      `显示宽度 ${brief.title_width} · 建议区间 24–64；中文按 2、西文按 1 估算`,
      brief.suggested_title,
      "推荐标题",
      [content, h("p", { class: "rationale" }, brief.title_rationale)]
    );
  }

  function renderMetaCard(report) {
    const brief = report.brief;
    return briefCard(
      "搜索结果预览与 Meta 摘要",
      `显示宽度 ${brief.meta_width} · 建议区间 120–320；摘要用于搜索结果与分享文案`,
      brief.suggested_meta_description,
      "建议摘要",
      [
        serpPreview(brief, report),
        h("p", { class: "issue-label" }, "SUGGESTED META DESCRIPTION / 建议摘要"),
        h("p", { class: "copy-value is-body" }, brief.suggested_meta_description),
        h("p", { class: "rationale" }, brief.meta_rationale),
      ]
    );
  }

  function renderH1Card(report) {
    const brief = report.brief;
    return briefCard(
      "建议 H1",
      "全页只保留一个 H1，直接说明主题；与标题说的是同一件事。",
      brief.suggested_h1,
      "建议 H1",
      [h("p", { class: "copy-value" }, brief.suggested_h1), h("p", { class: "rationale" }, brief.h1_rationale)]
    );
  }

  function renderOutlineCard(report) {
    const brief = report.brief;
    const list = brief.outline.map((item) =>
      h(
        "li",
        { class: `outline-item is-level-${item.level}${item.source === "suggested" ? " is-suggested" : ""}` },
        h("span", { class: "outline-level" }, `H${item.level}`),
        h(
          "div",
          { class: "outline-copy" },
          h("p", { class: "outline-text" }, item.text, item.source === "suggested" ? h("span", { class: "tag-new" }, "建议补充") : null),
          item.note ? h("p", { class: "outline-note" }, item.note) : null
        )
      )
    );
    return briefCard(
      "建议大纲",
      "保留现有 H2/H3 主干，只在结构与覆盖不足处补缺；「建议补充」不是页面原文。",
      brief.outline_markdown,
      "大纲 Markdown",
      [h("ol", { class: "outline-list" }, list)]
    );
  }

  function renderFaqCard(report) {
    const brief = report.brief;
    const list = brief.faq.map((item) =>
      h(
        "li",
        { class: "faq-item" },
        h(
          "p",
          { class: "faq-q" },
          h("span", { class: `faq-source${item.source === "suggested" ? " is-suggested" : ""}` }, item.source === "suggested" ? "建议新增" : "页面已有"),
          h("span", { class: "faq-q-text" }, item.question)
        ),
        h("p", { class: "faq-hint" }, item.answer_hint)
      )
    );
    return briefCard(
      "FAQ 问题",
      "问句要具体，回答要直接；已有问题来自页面 H2–H4，建议新增问题会标明。",
      brief.faq_markdown,
      "FAQ 问题清单",
      [h("ol", { class: "faq-list" }, list)]
    );
  }

  function renderInternalLinksCard(report) {
    const brief = report.brief;
    const items = brief.internal_links.map((idea) =>
      h(
        "li",
        { class: "link-idea" },
        h("span", { class: `link-dot${idea.url ? "" : " is-proposed"}`, "aria-hidden": "true" }),
        h(
          "div",
          { class: "link-idea-body" },
          h("p", { class: "link-idea-title" }, idea.target),
          idea.url ? h("code", { class: "link-idea-url" }, idea.url) : h("span", { class: "link-idea-url" }, "未检测到对应站内 URL，需人工确认或新建"),
          h(
            "p",
            { class: "link-idea-anchor" },
            h("span", { class: `link-idea-source${idea.url ? "" : " is-proposed"}` }, idea.url ? "已有站内目标" : "建议确认 / 新建"),
            "建议锚文本：",
            h("strong", {}, idea.anchor),
            ` · ${idea.action}`
          )
        )
      )
    );
    return briefCard(
      "站内链接建议",
      "优先使用页面中真实存在的站内目标；「建议确认 / 新建」需先人工核实，不会自动创建 URL。",
      brief.internal_links_markdown,
      "内链建议",
      [h("ul", { class: "link-idea-list" }, items)]
    );
  }

  function renderQuickAnswerCard(report) {
    const answer = report.brief.quick_answer;
    const isExisting = answer.source === "existing";
    return briefCard(
      "开头直接回答",
      isExisting ? "页面已有可被开头引用的回答块（取自真实 HTML）。" : "建议模板：用真实结论、事实与来源替换方括号内容。",
      answer.text,
      "直接回答",
      [
        h(
          "p",
          { class: "schema-meta" },
          h("span", { class: "schema-type" }, isExisting ? "页面已有" : "建议模板"),
          h("span", { class: "schema-status" }, answer.label || "")
        ),
        h("p", { class: "copy-value is-body" }, answer.text),
      ]
    );
  }

  function renderSchemaCard(report) {
    const brief = report.brief;
    return briefCard(
      "Schema 建议",
      "只标记页面真实存在的内容；JSON-LD 存在不等于一定获得富媒体结果。",
      null,
      "",
      [
        h(
          "div",
          { class: "schema-meta" },
          h("span", { class: "schema-type" }, brief.schema_type),
          h("span", { class: "schema-status" }, SCHEMA_STATUS_LABELS[brief.schema_status] || brief.schema_status),
          ...(brief.schema_supporting || []).map((item) => h("span", { class: "schema-support" }, `可配合：${item}`))
        ),
        h("p", { class: "schema-rationale" }, brief.schema_rationale),
        h("p", { class: "schema-note" }, brief.schema_note),
        codeBlock(brief.schema_jsonld, { label: "JSON-LD / REFERENCE SNIPPET", toast: "JSON-LD 片段已复制" }),
      ]
    );
  }

  function snippetItem(options) {
    const body = [h("p", { class: "snippet-note" }, options.note)];
    if (options.code) {
      body.push(codeBlock(options.text, { label: options.label || "HTML SNIPPET", light: true, toast: `${options.title} 已复制` }));
    } else {
      body.push(h("p", { class: "snippet-text" }, options.text));
      body.push(
        h(
          "button",
          { class: "copy-inline", type: "button", onClick: () => copyText(options.text, `${options.title} 已复制`) },
          icon("copy"),
          "复制这一段"
        )
      );
    }
    return h(
      "details",
      { class: "snippet", open: Boolean(options.open) },
      h("summary", {}, options.title),
      h("div", { class: "snippet-body" }, body)
    );
  }

  function renderSnippetStack(report) {
    const brief = report.brief;
    const snippets = [
      { title: "Open Graph 与 Twitter / X 卡片", note: "以下模板使用建议标题、摘要与已有或占位图片；占位 URL 与图片需替换后再发布。", text: brief.social_snippet, code: true, label: "META TAGS" },
      { title: "canonical", note: brief.canonical_note, text: brief.canonical_snippet, code: true, label: "HTML" },
      { title: "robots meta", note: brief.robots_note, text: brief.robots_snippet, code: true, label: "HTML" },
      { title: "移动端 viewport", note: "若页面已有合适的 viewport，保留亦可；此处给出标准写法。", text: brief.viewport_snippet, code: true, label: "HTML" },
      { title: "<html lang> 语言声明", note: brief.lang_note, text: brief.lang_snippet, code: true, label: "HTML" },
      { title: "作者署名模板", note: brief.author_byline_note, text: brief.author_byline_template },
      { title: "日期展示与更新", note: "只写真实日期；更新时同步可见日期、article 元数据与 JSON-LD。", text: brief.date_display_note },
      { title: "信任入口清单", note: "按站点实际情况补齐；不要保留不可访问的占位页面。", text: brief.trust_links_checklist },
      { title: "图片替代文本", note: "alt 应描述画面主体与语境；纯装饰图片使用 alt=\"\"。", text: brief.image_alt_example },
      { title: "可核验证据清单", note: "关键数字与结论要能追溯到来源；没有来源就删掉或标注待核实。", text: brief.evidence_checklist },
    ];
    return briefCard(
      "其他可复制片段",
      "技术设置、信任信号与内容写法，一次展开复制；方括号占位内容须人工替换。",
      null,
      "",
      [h("div", { class: "snippet-stack" }, snippets.map((item) => snippetItem(item)))]
    );
  }

  function renderBriefPanel(report) {
    const panel = h("div", { class: "panel brief-panel" });
    panel.appendChild(briefLead(report));
    panel.appendChild(
      h(
        "div",
        { class: "brief-grid" },
        h(
          "div",
          { class: "brief-col" },
          renderTitleCard(report),
          renderH1Card(report),
          renderOutlineCard(report),
          renderFaqCard(report),
          renderInternalLinksCard(report)
        ),
        h(
          "div",
          { class: "brief-col" },
          renderMetaCard(report),
          renderQuickAnswerCard(report),
          renderSchemaCard(report),
          renderSnippetStack(report)
        )
      )
    );
    return panel;
  }

  // -------------------------------------------------------------- plan view

  function renderPlanHero(report) {
    const plan = report.plan;
    return h(
      "section",
      { class: "plan-hero" },
      h(
        "div",
        { class: "plan-hero-main" },
        h("p", { class: "eyebrow-light" }, "30-DAY ACTION PLAN / 30 天行动计划"),
        h("h3", {}, plan.goal),
        h("p", { class: "plan-hero-copy" }, plan.target_note),
        h(
          "div",
          { class: "plan-meta-row" },
          h("span", { class: "plan-meta-chip" }, `${plan.task_count} 项任务`),
          h("span", { class: "plan-meta-chip" }, `预计 ${plan.total_hours} 小时`),
          h("span", { class: "plan-meta-chip" }, `负责人占位：${plan.owner_placeholder}`),
          h("span", { class: "plan-meta-chip" }, `P0 ${plan.priority_counts.P0} · P1 ${plan.priority_counts.P1} · P2 ${plan.priority_counts.P2}`)
        ),
        h(
          "div",
          { class: "plan-actions" },
          h(
            "button",
            { class: "btn btn-on-dark", type: "button", onClick: () => copyText(report.exports.plan_markdown, "30 天计划 Markdown 已复制") },
            icon("copy"),
            "复制计划 Markdown"
          ),
          h("button", { class: "btn btn-lime", type: "button", onClick: () => downloadPlanCsv(report) }, icon("download"), "下载计划 .csv"),
          h("button", { class: "btn btn-on-dark", type: "button", onClick: () => downloadPlanMarkdown(report) }, icon("download"), "下载计划 .md")
        )
      ),
      h(
        "div",
        { class: "plan-target", "aria-label": `审计分基线 ${plan.baseline_score}，内部目标不低于 ${plan.target_score}` },
        h("div", { class: "plan-target-score" }, h("span", {}, "BASE 基线"), h("strong", {}, String(plan.baseline_score))),
        h("span", { class: "plan-target-arrow", "aria-hidden": "true" }, "→"),
        h("div", { class: "plan-target-score" }, h("span", {}, "TARGET 内部目标"), h("strong", { class: "is-target" }, `≥${plan.target_score}`))
      )
    );
  }

  function selectWeek(week) {
    if (!state.report || state.activeTab !== "plan") return;
    state.selectedWeek = week;
    renderActivePanel({ focusWeek: week });
  }

  function renderPlanWeeks(report) {
    const plan = report.plan;
    return h(
      "div",
      { class: "plan-weeks", role: "group", "aria-label": "按周查看 30 天计划" },
      plan.weeks.map((week) => {
        const active = state.selectedWeek === week.week;
        return h(
          "button",
          {
            class: `plan-week${active ? " is-active" : ""}`,
            type: "button",
            "data-week": week.week,
            "aria-pressed": active ? "true" : "false",
            onClick: () => selectWeek(week.week),
          },
          h(
            "span",
            { class: "plan-week-top" },
            h("span", { class: "plan-week-label" }, week.label),
            h("span", { class: "plan-week-count" }, `${week.task_count} 项`)
          ),
          h("h4", {}, week.theme),
          h("p", {}, `${week.days} · 约 ${fmtMinutes(week.estimated_minutes)}`)
        );
      })
    );
  }

  function renderTask(task) {
    return h(
      "article",
      { class: "task" },
      h(
        "div",
        { class: "task-day" },
        h("span", { class: "task-day-badge" }, task.day_label),
        h("span", { class: "task-id" }, task.id)
      ),
      h(
        "div",
        { class: "task-main" },
        h(
          "div",
          { class: "task-head" },
          priorityBadge(task.priority),
          h("span", { class: "prio-note" }, task.owner_placeholder ? "负责人待指定" : ""),
          h("h4", { class: "task-title" }, task.title)
        ),
        h("p", { class: "task-detail" }, task.detail),
        h("p", { class: "task-accept" }, h("strong", {}, "验收标准："), task.acceptance),
        h(
          "div",
          { class: "task-foot" },
          h("span", { class: "task-foot-item task-owner" }, icon("user"), task.owner),
          h("span", { class: "task-foot-item" }, icon("clock"), `约 ${task.estimated_minutes} 分钟`),
          task.related_check ? h("span", { class: "task-foot-item" }, `关联检查：${task.related_check}`) : null
        )
      )
    );
  }

  function renderPlanWeekDetail(report) {
    const plan = report.plan;
    const week = plan.weeks.find((item) => item.week === state.selectedWeek) || plan.weeks[0];
    const tasks = plan.tasks.filter((task) => task.week === week.week);
    return h(
      "section",
      { class: "plan-week-detail", "aria-label": `${week.label}任务` },
      h(
        "div",
        { class: "plan-week-detail-head" },
        h("div", {}, h("h3", {}, `${week.label} · ${week.theme}`), h("p", {}, week.outcome)),
        h(
          "div",
          { class: "plan-week-detail-meta" },
          h("span", { class: "schema-status" }, week.days),
          h("span", { class: "schema-status" }, `${week.task_count} 项任务`),
          h("span", { class: "schema-status" }, `约 ${fmtMinutes(week.estimated_minutes)}`)
        )
      ),
      h("div", { class: "task-list" }, tasks.map((task) => renderTask(task)))
    );
  }

  function renderPlanPanel(report) {
    const plan = report.plan;
    const panel = h("div", { class: "panel plan-panel" });
    panel.appendChild(renderPlanHero(report));
    panel.appendChild(renderPlanWeeks(report));
    panel.appendChild(renderPlanWeekDetail(report));
    panel.appendChild(
      h(
        "div",
        { class: "plan-measure" },
        h(
          "section",
          { class: "measure-card" },
          h("h4", {}, "怎么判断这 30 天是否有效"),
          h("ul", { class: "measure-list" }, plan.measurement.map((item) => h("li", {}, item)))
        ),
        h(
          "section",
          { class: "measure-card" },
          h("h4", {}, "执行备注"),
          h("ul", { class: "measure-list is-notes" }, plan.notes.map((item) => h("li", {}, item)))
        )
      )
    );
    return panel;
  }

  // ------------------------------------------------------------------- init

  function bindEvents() {
    const tabs = Array.from(document.querySelectorAll(".source-tab"));
    tabs.forEach((button, index) => {
      button.addEventListener("click", () => selectSourceTab(button.getAttribute("data-source-tab")));
      button.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        let next = index;
        if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
        if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
        if (event.key === "Home") next = 0;
        if (event.key === "End") next = tabs.length - 1;
        selectSourceTab(tabs[next].getAttribute("data-source-tab"), { focus: true });
      });
    });

    $("auditForm").addEventListener("submit", (event) => {
      event.preventDefault();
      if (state.loading) return;
      clearFormError();
      const keywords = parseKeywords($("keywordsInput").value);
      if (keywords.length > 12) {
        showFormError("最多提供 12 个关键词，请合并同义或长尾词后再试。");
        $("keywordsInput").focus();
        return;
      }
      if (keywords.some((keyword) => keyword.length > 60)) {
        showFormError("单个关键词不能超过 60 个字符，请缩短后再试。");
        $("keywordsInput").focus();
        return;
      }
      if (state.sourceTab === "url") {
        const url = $("urlInput").value.trim();
        if (!url) {
          showFormError("请输入一个公开的 http(s) 页面网址。");
          $("urlInput").focus();
          return;
        }
        runAnalysis({ mode: "url", url, keywords }, { button: "audit", view: "issues" });
      } else {
        const html = $("htmlInput").value;
        if (!html.trim()) {
          showFormError("请粘贴页面 HTML 源码，或切换到“网页 URL”。");
          $("htmlInput").focus();
          return;
        }
        if (html.length > 1000000) {
          showFormError("粘贴的 HTML 过长（上限约 1,000,000 字符），请截取主体页面或改用 URL 模式。");
          $("htmlInput").focus();
          return;
        }
        const baseUrl = $("baseUrlInput").value.trim();
        const payload = { mode: "html", html, keywords };
        if (baseUrl) payload.base_url = baseUrl;
        runAnalysis(payload, { button: "audit", view: "issues" });
      }
    });

    $("demoBtn").addEventListener("click", () => runDemo({ view: "issues" }));
    $("topDemoBtn").addEventListener("click", () => runDemo({ view: "issues" }));
  }

  function bootFromQuery() {
    const params = new URLSearchParams(window.location.search);
    if (params.get("demo") === "1") {
      const requested = params.get("view");
      const view = VIEWS.includes(requested) ? requested : "issues";
      runDemo({ view, auto: true });
    }
  }

  function init() {
    bindEvents();
    bootFromQuery();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
