(options = {}) => {
  const MAX_ELEMENTS = Number(options.maxElements || 5000);
  const TEXT_LIMIT = Number(options.textLimit || 3000);
  const LABEL_LIMIT = 180;
  const SKIP_TAGS = new Set([
    "script", "style", "noscript", "template", "meta", "link", "title",
    "head", "br", "hr", "wbr", "source", "track", "param", "base",
    "svg", "path", "circle", "rect", "line", "polyline", "polygon",
    "g", "defs", "use", "symbol", "clippath", "mask", "pattern"
  ]);
  const TEXT_TAGS = new Set([
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote", "pre",
    "figcaption", "li", "dt", "dd", "a", "button", "label", "summary",
    "th", "td", "caption", "legend", "address"
  ]);
  const FORM_TAGS = new Set(["input", "select", "textarea"]);
  const LANDMARK_TAGS = new Set(["header", "nav", "main", "footer", "aside", "form", "dialog"]);
  const CONTAINER_TAGS = new Set([
    "div", "section", "article", "aside", "header", "footer", "main",
    "nav", "form", "fieldset", "figure", "table", "thead", "tbody",
    "tfoot", "tr", "dialog"
  ]);
  const INTERACTIVE_ROLES = new Set([
    "button", "link", "menuitem", "menuitemcheckbox", "menuitemradio",
    "tab", "switch", "checkbox", "radio", "textbox", "combobox",
    "searchbox", "slider", "spinbutton", "option"
  ]);
  const LANDMARK_ROLES = new Set([
    "banner", "navigation", "main", "contentinfo", "complementary",
    "search", "dialog", "alertdialog", "form", "region"
  ]);
  const SEMANTIC_TOKEN_RE = /(hero|banner|card|panel|modal|popup|dialog|menu|nav|header|footer|content|main|sidebar|search|form|cookie|consent|alert|toast|toolbar|breadcrumb|pagination|tab|accordion|slider|carousel|gallery|product|price|cart|checkout|login|auth)/i;
  const BLOCK_CHILD_SELECTOR = "address,article,aside,blockquote,details,dialog,div,dl,fieldset,figcaption,figure,footer,form,h1,h2,h3,h4,h5,h6,header,hr,main,nav,ol,p,pre,section,table,ul";

  const norm = (value) => {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/[\u200b-\u200f\u202a-\u202e\ufeff]/g, "")
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  };

  const clip = (value, limit) => {
    const text = norm(value);
    if (!text || text.length <= limit) return text;
    return text.slice(0, Math.max(0, limit - 1)).trimEnd() + "…";
  };

  const round = (value) => Math.round(Number(value || 0) * 10) / 10;

  const absoluteUrl = (value) => {
    if (!value) return null;
    try {
      const url = new URL(value, document.baseURI);
      if (url.protocol === "javascript:" || url.protocol === "data:") return null;
      return url.href;
    } catch (_) {
      return String(value);
    }
  };

  const isVisible = (el, cs, rect) => {
    if (!rect || rect.width < 1 || rect.height < 1) return false;
    if (cs.display === "none" || cs.visibility === "hidden" || cs.visibility === "collapse") return false;
    if (cs.contentVisibility === "hidden") return false;
    if (Number.parseFloat(cs.opacity || "1") < 0.03) return false;
    if (el.closest("[hidden]")) return false;
    return true;
  };

  const hasBlockChild = (el) => {
    for (const child of el.children) {
      if (child.matches(BLOCK_CHILD_SELECTOR)) return true;
    }
    return false;
  };

  const ownText = (el) => {
    const chunks = [];
    for (const node of el.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) chunks.push(node.nodeValue || "");
    }
    return norm(chunks.join(" "));
  };

  const labelText = (node) => {
    if (!node) return "";
    const clone = node.cloneNode(true);
    clone.querySelectorAll("input,select,textarea,button,option").forEach((child) => child.remove());
    return norm(clone.textContent || "");
  };

  const effectiveAlt = (el) => {
    const alt = norm(el.getAttribute("alt"));
    if (alt) return alt;
    const figure = el.closest("figure");
    if (!figure) return "";
    const caption = figure.querySelector("figcaption");
    return norm(caption ? (caption.innerText || caption.textContent || "") : "");
  };

  const fullText = (el) => {
    if (!el) return "";
    if (el.tagName === "IMG") return effectiveAlt(el);
    if (el.tagName === "INPUT") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["button", "submit", "reset"].includes(type)) return norm(el.value || el.getAttribute("aria-label") || "");
      return "";
    }
    if (el.tagName === "SELECT") {
      const selected = Array.from(el.selectedOptions || []).map((option) => option.textContent || "");
      return norm(selected.join(" "));
    }
    if (el.tagName === "TEXTAREA") return "";
    if (el.tagName === "A") {
      const text = norm(el.innerText || el.textContent || "");
      if (text) return text;
      const image = el.querySelector("img[alt]");
      return norm(image ? image.getAttribute("alt") : "");
    }
    if (el.tagName === "LABEL") return labelText(el);
    const tag = el.tagName.toLowerCase();
    const role = norm(el.getAttribute("role")).toLowerCase();
    if (["heading", "button", "link", "menuitem", "tab", "option", "checkbox", "radio", "switch"].includes(role)) {
      return norm(el.innerText || el.textContent || "");
    }
    if (CONTAINER_TAGS.has(tag)) {
      let text = ownText(el);
      if (!text && ["figure", "dialog", "tr", "caption"].includes(tag)) {
        text = norm(el.innerText || "");
      }
      return text;
    }
    return norm(el.innerText || el.textContent || "");
  };

  const labelFor = (el, text) => {
    const ariaLabel = norm(el.getAttribute("aria-label"));
    if (ariaLabel) return clip(ariaLabel, LABEL_LIMIT);

    const labelledBy = norm(el.getAttribute("aria-labelledby"));
    if (labelledBy) {
      const parts = labelledBy.split(/\s+/)
        .map((id) => document.getElementById(id))
        .filter(Boolean)
        .map((node) => labelText(node));
      const joined = norm(parts.join(" "));
      if (joined) return clip(joined, LABEL_LIMIT);
    }

    if (el.tagName === "IMG") {
      const alt = effectiveAlt(el);
      if (alt) return clip(alt, LABEL_LIMIT);
      try {
        const source = el.currentSrc || el.src || "";
        const name = new URL(source, document.baseURI).pathname.split("/").pop();
        if (name) return clip(decodeURIComponent(name), LABEL_LIMIT);
      } catch (_) {}
    }

    if (el.tagName === "INPUT") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["button", "submit", "reset"].includes(type)) {
        const value = norm(el.value);
        if (value) return clip(value, LABEL_LIMIT);
      }
    }

    if (el.labels && el.labels.length) {
      const labels = Array.from(el.labels).map((node) => labelText(node));
      const joined = norm(labels.join(" "));
      if (joined) return clip(joined, LABEL_LIMIT);
    }

    if (el.tagName === "INPUT") {
      const placeholder = norm(el.getAttribute("placeholder"));
      if (placeholder) return clip(placeholder, LABEL_LIMIT);
    }

    if ((el.tagName === "A" || el.tagName === "BUTTON") && text) {
      return clip(text, LABEL_LIMIT);
    }

    const title = norm(el.getAttribute("title"));
    if (title) return clip(title, LABEL_LIMIT);

    if (el.tagName === "INPUT") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      const name = norm(el.getAttribute("name"));
      const placeholder = type === "search" ? "поиск" : type === "password" ? "пароль" : type;
      return clip(name || placeholder, LABEL_LIMIT);
    }

    if (text) return clip(text, LABEL_LIMIT);
    return "";
  };

  const semanticDiv = (el, cs, rect) => {
    const tag = el.tagName.toLowerCase();
    const role = norm(el.getAttribute("role")).toLowerCase();
    if (role && role !== "presentation" && role !== "none") return true;
    if (el.hasAttribute("onclick") || el.hasAttribute("contenteditable")) return true;
    if (norm(el.getAttribute("aria-label"))) return true;
    const token = `${el.id || ""} ${el.className && typeof el.className === "string" ? el.className : ""}`;
    if (SEMANTIC_TOKEN_RE.test(token)) return true;
    if (tag === "div") {
      const direct = ownText(el);
      if (direct.length >= 18 && !hasBlockChild(el)) return true;
      const parentTag = el.parentElement ? el.parentElement.tagName.toLowerCase() : "";
      if (["body", "main"].includes(parentTag) && rect.width * rect.height >= 12000 && el.querySelector("h1,h2,h3,section,article,form,nav,img")) {
        return true;
      }
    }
    return false;
  };

  const considerElement = (el, cs, rect) => {
    const tag = el.tagName.toLowerCase();
    if (SKIP_TAGS.has(tag)) return false;
    if (el.namespaceURI && el.namespaceURI.includes("svg")) return false;
    if (tag === "div" || tag === "span") return semanticDiv(el, cs, rect);
    if (el.hasAttribute("role") && !["presentation", "none"].includes(norm(el.getAttribute("role")).toLowerCase())) return true;
    if (el.hasAttribute("onclick") && !["html", "body"].includes(tag)) return true;
    if (TEXT_TAGS.has(tag) || FORM_TAGS.has(tag)) return true;
    if (CONTAINER_TAGS.has(tag)) return true;
    if (["img", "picture", "video", "audio", "iframe", "canvas", "details", "summary"].includes(tag)) return true;
    return false;
  };

  const landmarkKind = (el) => {
    const tag = el.tagName.toLowerCase();
    if (LANDMARK_TAGS.has(tag)) return tag;
    const role = norm(el.getAttribute("role")).toLowerCase();
    const map = {
      banner: "header",
      navigation: "nav",
      main: "main",
      contentinfo: "footer",
      complementary: "aside",
      search: "search",
      dialog: "dialog",
      alertdialog: "dialog",
      form: "form"
    };
    return map[role] || null;
  };

  const regionFor = (el) => {
    let node = el;
    while (node && node.nodeType === 1) {
      const tag = node.tagName.toLowerCase();
      const role = norm(node.getAttribute("role")).toLowerCase();
      if (tag === "main" || role === "main") return "main";
      if (tag === "header" || role === "banner") return "header";
      if (tag === "nav" || role === "navigation") return "nav";
      if (tag === "footer" || role === "contentinfo") return "footer";
      if (tag === "aside" || role === "complementary") return "aside";
      if (tag === "form" || role === "form" || role === "search") return "form";
      if (tag === "dialog" || role === "dialog" || role === "alertdialog") return "dialog";
      if (tag === "article") return "article";
      node = node.parentElement;
    }
    return "body";
  };

  const selectorFor = (el) => {
    try {
      if (el.id) {
        const idSelector = "#" + CSS.escape(el.id);
        if (document.querySelectorAll(idSelector).length === 1) return idSelector;
      }
      const parts = [];
      let node = el;
      let guard = 0;
      while (node && node.nodeType === 1 && node !== document.documentElement && guard < 7) {
        let part = node.tagName.toLowerCase();
        if (node.id) {
          const idSelector = "#" + CSS.escape(node.id);
          if (document.querySelectorAll(idSelector).length === 1) {
            parts.unshift(idSelector);
            break;
          }
        }
        if (node.parentElement) {
          const siblings = Array.from(node.parentElement.children).filter((child) => child.tagName === node.tagName);
          if (siblings.length > 1) part += ":nth-of-type(" + (siblings.indexOf(node) + 1) + ")";
        }
        parts.unshift(part);
        node = node.parentElement;
        guard += 1;
      }
      return parts.join(" > ");
    } catch (_) {
      return el.tagName.toLowerCase();
    }
  };

  const root = document.body;
  if (!root) {
    return {
      error: "document.body отсутствует",
      title: document.title,
      url: location.href,
      elements: []
    };
  }

  const allNodes = Array.from(root.querySelectorAll("*"));
  const candidates = [];
  let hiddenSkipped = 0;
  let filteredOut = 0;
  let truncated = false;

  for (const el of allNodes) {
    if (candidates.length >= MAX_ELEMENTS) {
      truncated = true;
      break;
    }
    const tag = el.tagName.toLowerCase();
    if (SKIP_TAGS.has(tag)) continue;
    const cs = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    if (!isVisible(el, cs, rect)) {
      hiddenSkipped += 1;
      continue;
    }
    if (!considerElement(el, cs, rect)) {
      filteredOut += 1;
      continue;
    }
    candidates.push({ el, cs, rect });
  }

  const idMap = new Map();
  const byId = new Map();
  const elements = [];
  const allData = candidates.map(({ el, cs, rect }, index) => {
    const tag = el.tagName.toLowerCase();
    const role = norm(el.getAttribute("role")).toLowerCase() || null;
    const landmark = landmarkKind(el);
    const text = clip(fullText(el), TEXT_LIMIT);
    const rawValue = el.tagName === "INPUT" ? norm(el.value) : "";
    const inputType = el.tagName === "INPUT" ? (el.getAttribute("type") || "text").toLowerCase() : null;
    const isButtonInput = inputType && ["button", "submit", "reset"].includes(inputType);
    const linkHref = tag === "a" ? absoluteUrl(el.getAttribute("href")) : null;
    const imgSrc = tag === "img" ? absoluteUrl(el.getAttribute("src") || el.currentSrc) : null;
    const currentSrc = tag === "img" ? absoluteUrl(el.currentSrc || el.getAttribute("src")) : null;
    const label = labelFor(el, text);
    const explicitRole = role || null;
    const interactive = (
      ["a", "button", "input", "select", "textarea", "summary"].includes(tag) ||
      INTERACTIVE_ROLES.has(explicitRole || "") ||
      el.hasAttribute("onclick") ||
      (el.hasAttribute("tabindex") && Number(el.getAttribute("tabindex")) >= 0)
    );

    const box = {
      x: round(rect.left + window.scrollX),
      y: round(rect.top + window.scrollY),
      width: round(rect.width),
      height: round(rect.height)
    };

    const style = {
      display: cs.display,
      position: cs.position,
      zIndex: cs.zIndex,
      fontSize: round(parseFloat(cs.fontSize)),
      fontWeight: cs.fontWeight,
      fontFamily: clip((cs.fontFamily || "").split(",")[0].replace(/["']/g, ""), 80),
      color: cs.color,
      backgroundColor: cs.backgroundColor === "rgba(0, 0, 0, 0)" ? null : cs.backgroundColor,
      textAlign: cs.textAlign,
      lineHeight: cs.lineHeight,
      overflow: cs.overflow,
      textTransform: cs.textTransform
    };
    const pinnedMap = window.__siteSnapPinned instanceof Map ? window.__siteSnapPinned : new Map();
    const pinnedPosition = pinnedMap.get(el) || (["fixed", "sticky"].includes(style.position) ? style.position : null);
    const flags = pinnedPosition ? [pinnedPosition] : [];
    const overlay = el.closest("#wmde-banner-app, [id*='banner-app'], [class*='fundraising'], [class*='centralnotice'], [aria-label*='Fundraising' i]");

    const classes = Array.from(el.classList || []).slice(0, 12);
    const optionsList = tag === "select"
      ? Array.from(el.options || []).slice(0, 60).map((option) => ({
          value: clip(option.value, 120),
          text: clip(option.textContent, 120),
          selected: !!option.selected,
          disabled: !!option.disabled
        }))
      : [];

    const data = {
      id: "e" + (index + 1),
      parent_id: null,
      depth: 0,
      order: index,
      tag,
      role: explicitRole,
      landmark: landmark,
      is_landmark: !!landmark,
      category: null,
      label,
      text,
      text_length: text.length,
      box,
      visible: true,
      in_viewport: rect.top < window.innerHeight && rect.bottom > 0 && rect.left < window.innerWidth && rect.right > 0,
      region: regionFor(el),
      landmark_id: null,
      selector: selectorFor(el),
      dom_id: el.id || null,
      classes,
      href: linkHref,
      src: imgSrc,
      current_src: currentSrc,
      alt: tag === "img" ? clip(effectiveAlt(el), 500) : null,
      alt_source: tag === "img" ? (norm(el.getAttribute("alt")) ? "attribute" : effectiveAlt(el) ? "figcaption" : null) : null,
      natural_width: tag === "img" ? Math.round(el.naturalWidth || 0) : null,
      natural_height: tag === "img" ? Math.round(el.naturalHeight || 0) : null,
      loading: tag === "img" ? el.getAttribute("loading") : null,
      title: clip(el.getAttribute("title"), 300),
      type: el.getAttribute("type") || null,
      input_type: inputType,
      name: el.getAttribute("name") || null,
      placeholder: clip(el.getAttribute("placeholder"), 200),
      value: isButtonInput ? clip(rawValue, 200) : null,
      options: optionsList,
      required: !!el.required,
      disabled: !!el.disabled,
      checked: typeof el.checked === "boolean" ? el.checked : null,
      multiple: !!el.multiple,
      readonly: !!el.readOnly,
      autocomplete: el.getAttribute("autocomplete") || null,
      target: el.getAttribute("target") || null,
      rel: el.getAttribute("rel") || null,
      action: tag === "form" ? absoluteUrl(el.getAttribute("action") || "") : null,
      method: tag === "form" ? (el.getAttribute("method") || "get").toLowerCase() : null,
      enctype: tag === "form" ? (el.getAttribute("enctype") || null) : null,
      aria_label: clip(el.getAttribute("aria-label"), 300),
      aria_expanded: el.getAttribute("aria-expanded"),
      aria_controls: el.getAttribute("aria-controls"),
      aria_hidden: el.getAttribute("aria-hidden"),
      aria_level: el.getAttribute("aria-level"),
      tabindex: el.getAttribute("tabindex"),
      contenteditable: el.getAttribute("contenteditable"),
      interactive,
      in_form: false,
      form_id: null,
      style,
      importance: 0,
      pinned_at_scroll: !!pinnedPosition,
      is_overlay: !!overlay,
      flags
    };

    return { el, data };
  });

  allData.forEach(({ el, data }) => {
    byId.set(data.id, data);
    idMap.set(el, data.id);
  });

  for (const { el, data } of allData) {
    let parent = el.parentElement;
    while (parent && !idMap.has(parent)) parent = parent.parentElement;
    if (parent && idMap.has(parent)) {
      const parentId = idMap.get(parent);
      data.parent_id = parentId;
      const parentData = byId.get(parentId);
      data.depth = parentData ? parentData.depth + 1 : 0;
    }

    let landmarkNode = el;
    while (landmarkNode && landmarkNode.nodeType === 1) {
      if (idMap.has(landmarkNode)) {
        const candidate = byId.get(idMap.get(landmarkNode));
        if (candidate && candidate.is_landmark) {
          data.landmark_id = candidate.id;
          break;
        }
      }
      landmarkNode = landmarkNode.parentElement;
    }

    const form = el.closest("form");
    if (form && idMap.has(form)) {
      data.in_form = true;
      data.form_id = idMap.get(form);
    }
  }

  const visibleElements = allData.map(({ data }) => data);

  const tableCellText = (cell) => {
    const text = norm(cell.innerText || cell.textContent || "");
    if (text) return text;
    return norm(Array.from(cell.querySelectorAll("img[alt]")).map((img) => img.getAttribute("alt") || "").join(" "));
  };

  const expandTableRows = (rows) => {
    const grid = [];
    rows.forEach((row, rowIndex) => {
      if (!grid[rowIndex]) grid[rowIndex] = [];
      let columnIndex = 0;
      Array.from(row.cells || []).forEach((cell) => {
        while (grid[rowIndex][columnIndex] !== undefined) columnIndex += 1;
        const colspan = Math.max(1, Math.min(50, Number(cell.colSpan) || 1));
        const rowspan = Math.max(1, Math.min(100, Number(cell.rowSpan) || 1));
        const value = tableCellText(cell);
        for (let dr = 0; dr < rowspan; dr += 1) {
          if (!grid[rowIndex + dr]) grid[rowIndex + dr] = [];
          for (let dc = 0; dc < colspan; dc += 1) {
            grid[rowIndex + dr][columnIndex + dc] = value;
          }
        }
        columnIndex += colspan;
      });
    });
    return grid;
  };

  const tables = Array.from(document.querySelectorAll("table")).map((table, index) => {
    const rows = Array.from(table.rows || []);
    const grid = expandTableRows(rows);
    const columnCount = grid.reduce((maximum, row) => Math.max(maximum, row.length), 0);
    const headerRows = [];
    for (const row of rows) {
      const cells = Array.from(row.cells || []);
      if (cells.length > 0 && cells.every((cell) => cell.tagName === "TH")) {
        headerRows.push(row);
      } else {
        break;
      }
    }
    const headerGrids = expandTableRows(headerRows);
    const headers = [];
    for (let column = 0; column < columnCount; column += 1) {
      const values = [];
      for (const headerGrid of headerGrids) {
        const value = norm(headerGrid[column] || "");
        if (value && !values.includes(value)) values.push(value);
      }
      headers.push(clip(values.join(" / "), 200));
    }
    const headerCount = headerRows.length;
    const dataGrid = grid.slice(headerCount);
    const previewRows = dataGrid.slice(0, 8).map((row) => row.slice(0, 30).map((value) => value || ""));
    const caption = table.caption ? norm(table.caption.innerText || table.caption.textContent || "") : "";
    const tokens = `${table.id || ""} ${typeof table.className === "string" ? table.className : ""}`.toLowerCase();
    const role = norm(table.getAttribute("role")).toLowerCase();
    const isNav = !!(table.closest(".navbox, [role='navigation']") || /(navbox|nav-box|navigation)/.test(tokens) || role === "navigation");
    const isInfobox = !!(table.closest(".infobox") || /infobox/.test(tokens));
    const style = getComputedStyle(table);
    const rect = table.getBoundingClientRect();
    const visible = isVisible(table, style, rect);
    const text = norm(previewRows.map((row) => row.join(" | ")).join(" || "));
    return {
      id: idMap.get(table) || null,
      index: index + 1,
      kind: isNav ? "nav" : (isInfobox ? "infobox" : "data"),
      is_data: !isNav,
      is_navbox: isNav,
      caption: clip(caption, 300),
      headers: headers.filter(Boolean).slice(0, 40),
      header_row_index: headerCount ? 0 : -1,
      header_row_count: headerCount,
      row_count: rows.length,
      column_count: columnCount,
      rows: previewRows,
      text: clip(text || caption || headers.join(" | "), 2000),
      truncated: dataGrid.length > 8 || columnCount > 30,
      colspan_rowspan: rows.some((row) => Array.from(row.cells || []).some((cell) => (cell.colSpan || 1) > 1 || (cell.rowSpan || 1) > 1)),
      visible,
      box: visible ? {
        x: round(rect.left + window.scrollX),
        y: round(rect.top + window.scrollY),
        width: round(rect.width),
        height: round(rect.height)
      } : { x: 0, y: 0, width: 0, height: 0 },
      selector: table.id && document.querySelectorAll("#" + CSS.escape(table.id)).length === 1 ? "#" + CSS.escape(table.id) : null
    };
  });

  const styleSheets = Array.from(document.styleSheets).map((sheet) => {
    let rules = null;
    try {
      rules = sheet.cssRules ? sheet.cssRules.length : null;
    } catch (_) {
      rules = null;
    }
    return {
      href: absoluteUrl(sheet.href),
      media: sheet.media && sheet.media.mediaText ? clip(sheet.media.mediaText, 120) : "",
      disabled: !!sheet.disabled,
      rules
    };
  });

  const scripts = Array.from(document.scripts).map((script) => ({
    src: absoluteUrl(script.src),
    type: script.type || "",
    async: !!script.async,
    defer: !!script.defer,
    inline: !script.src,
    bytes: script.src ? 0 : (script.textContent || "").length
  }));

  const inlineStyleBytes = Array.from(document.querySelectorAll("style"))
    .reduce((total, node) => total + (node.textContent || "").length, 0);

  const doc = document.documentElement;
  const body = document.body;
  const documentWidth = Math.max(
    doc ? doc.scrollWidth : 0,
    body ? body.scrollWidth : 0,
    window.innerWidth
  );
  const documentHeight = Math.max(
    doc ? doc.scrollHeight : 0,
    body ? body.scrollHeight : 0,
    window.innerHeight
  );

  return {
    title: document.title || "",
    url: location.href,
    base_url: document.baseURI,
    lang: doc ? doc.lang || "" : "",
    direction: doc ? getComputedStyle(doc).direction : "ltr",
    charset: document.characterSet || "",
    referrer: document.referrer || "",
    ready_state: document.readyState,
    viewport: {
      width: Math.round(window.innerWidth),
      height: Math.round(window.innerHeight),
      dpr: round(window.devicePixelRatio || 1)
    },
    document: {
      width: Math.round(documentWidth),
      height: Math.round(documentHeight),
      scroll_x: round(window.scrollX),
      scroll_y: round(window.scrollY)
    },
    stats: {
      dom_nodes: allNodes.length,
      candidates: candidates.length,
      hidden_skipped: hiddenSkipped,
      filtered_out: filteredOut,
      truncated,
      max_elements: MAX_ELEMENTS
    },
    inline: {
      style_bytes: inlineStyleBytes,
      script_bytes: scripts.filter((script) => script.inline).reduce((total, script) => total + script.bytes, 0),
      stylesheets: styleSheets,
      scripts: scripts.slice(0, 200)
    },
    elements: visibleElements,
    tables
  };
}
