// Output remains text throughout. Only SGR styling is interpreted; links, cursor
// commands, OSC payloads, and terminal control strings never become DOM markup.
const COLORS = [
  "#353b4a", "#f0788a", "#78dba9", "#e8c878",
  "#85acff", "#c5a0f5", "#75d5de", "#d4d9e5",
  "#7c859a", "#ff9aaa", "#a0efbe", "#f8dfa3",
  "#a8c5ff", "#dfbbff", "#a3eef2", "#f4f5fa",
];

function indexedColor(value) {
  if (!Number.isInteger(value) || value < 0 || value > 255) return undefined;
  if (value < 16) return COLORS[value];
  if (value >= 232) {
    const gray = 8 + (value - 232) * 10;
    return `rgb(${gray}, ${gray}, ${gray})`;
  }
  const index = value - 16;
  const level = (number) => number === 0 ? 0 : 55 + number * 40;
  return `rgb(${level(Math.floor(index / 36))}, ${level(Math.floor(index / 6) % 6)}, ${level(index % 6)})`;
}

function applySgr(style, parameters) {
  const values = (parameters || "0").split(";").map((value) => value === "" ? 0 : Number(value));
  let next = { ...style };
  for (let i = 0; i < values.length; i++) {
    const code = values[i];
    if (code === 0) next = {};
    else if (code === 1) next.fontWeight = 700;
    else if (code === 2) next.opacity = 0.65;
    else if (code === 3) next.fontStyle = "italic";
    else if (code === 4) next.textDecoration = "underline";
    else if (code === 9) next.textDecoration = "line-through";
    else if (code === 22) { delete next.fontWeight; delete next.opacity; }
    else if (code === 23) delete next.fontStyle;
    else if (code === 24 || code === 29) delete next.textDecoration;
    else if (code === 39) delete next.color;
    else if (code === 49) delete next.backgroundColor;
    else if (code >= 30 && code <= 37) next.color = COLORS[code - 30];
    else if (code >= 90 && code <= 97) next.color = COLORS[code - 90 + 8];
    else if (code >= 40 && code <= 47) next.backgroundColor = COLORS[code - 40];
    else if (code >= 100 && code <= 107) next.backgroundColor = COLORS[code - 100 + 8];
    else if (code === 38 || code === 48) {
      const key = code === 38 ? "color" : "backgroundColor";
      if (values[i + 1] === 5) {
        const color = indexedColor(values[i + 2]);
        if (color) next[key] = color;
        i += 2;
      } else if (values[i + 1] === 2) {
        const rgb = values.slice(i + 2, i + 5);
        if (rgb.length === 3 && rgb.every((value) => Number.isInteger(value) && value >= 0 && value <= 255)) {
          next[key] = `rgb(${rgb.join(", ")})`;
        }
        i += 4;
      }
    }
  }
  return next;
}

function skipControlString(text, start, allowBell) {
  let index = start;
  while (index < text.length) {
    const code = text.charCodeAt(index);
    if ((allowBell && code === 7) || code === 0x9c) return index + 1;
    if (code === 27 && text[index + 1] === "\\") return index + 2;
    index++;
  }
  return text.length;
}

export function parseAnsi(text) {
  const segments = [];
  let style = {};
  let buffer = "";
  let index = 0;
  let styling = true;
  const flush = () => {
    if (!buffer) return;
    segments.push({ text: buffer, style: { ...style } });
    buffer = "";
    // Bound DOM size even for adversarial input that changes style every byte.
    if (segments.length >= 4096) { styling = false; style = {}; }
  };

  while (index < text.length) {
    const code = text.charCodeAt(index);
    if (code === 27 || code === 0x9b || code === 0x9d || code === 0x90 || code === 0x98 || code === 0x9e || code === 0x9f) {
      const escaped = code === 27;
      const kind = escaped ? text[index + 1] : ({ 155: "[", 157: "]", 144: "P", 152: "X", 158: "^", 159: "_" })[code];
      let cursor = index + (escaped ? 2 : 1);
      if (kind === "[") {
        const start = cursor;
        while (cursor < text.length && !(text.charCodeAt(cursor) >= 0x40 && text.charCodeAt(cursor) <= 0x7e)) cursor++;
        const parameters = text.slice(start, cursor);
        if (styling && text[cursor] === "m" && parameters.length <= 128 && /^[\d;]*$/.test(parameters)) {
          flush();
          if (styling) style = applySgr(style, parameters);
        }
        index = Math.min(cursor + 1, text.length);
      } else if (["]", "P", "X", "^", "_"].includes(kind)) {
        index = skipControlString(text, cursor, kind === "]");
      } else {
        // Consume ESC intermediate bytes (e.g. character-set selection) and final.
        cursor = index + 1;
        while (cursor < text.length && text.charCodeAt(cursor) >= 0x20 && text.charCodeAt(cursor) <= 0x2f) cursor++;
        index = Math.min(cursor + 1, text.length);
      }
      continue;
    }
    if (code === 13) {
      if (text[index + 1] !== "\n") buffer += "\n";
    } else if (code === 9 || code === 10 || (code >= 32 && !(code >= 0x7f && code <= 0x9f))) {
      buffer += text[index];
    }
    index++;
  }
  flush();
  return segments;
}
