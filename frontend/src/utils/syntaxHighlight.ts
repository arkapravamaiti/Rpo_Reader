export type SyntaxTokenKind =
  | "plain"
  | "keyword"
  | "string"
  | "comment"
  | "number"
  | "decorator"
  | "builtin"
  | "type";

export interface SyntaxToken {
  kind: SyntaxTokenKind;
  text: string;
}

const PY_KEYWORDS = new Set([
  "and", "as", "assert", "async", "await", "break", "class", "continue", "def",
  "del", "elif", "else", "except", "False", "finally", "for", "from", "global",
  "if", "import", "in", "is", "lambda", "None", "nonlocal", "not", "or", "pass",
  "raise", "return", "True", "try", "while", "with", "yield", "match", "case",
]);

const JS_KEYWORDS = new Set([
  "async", "await", "break", "case", "catch", "class", "const", "continue",
  "default", "delete", "do", "else", "enum", "export", "extends", "false",
  "finally", "for", "from", "function", "if", "implements", "import", "in",
  "instanceof", "interface", "let", "new", "null", "of", "private", "protected",
  "public", "readonly", "return", "static", "super", "switch", "this", "throw",
  "true", "try", "type", "typeof", "undefined", "var", "void", "while", "yield",
]);

const BUILTINS = new Set([
  "str", "int", "float", "bool", "list", "dict", "set", "tuple", "bytes", "object",
  "len", "range", "enumerate", "zip", "sorted", "reversed", "sum", "min", "max",
  "print", "isinstance", "issubclass", "getattr", "setattr", "hasattr", "super",
  "self", "cls", "any", "all", "map", "filter", "open", "repr", "type", "Path",
  "Promise", "Array", "Record", "Map", "Set", "Error", "console", "window", "document",
]);

export function inferLanguageFromPath(filePath: string): string {
  const lower = filePath.toLowerCase();
  if (lower.endsWith(".py") || lower.endsWith(".pyi")) return "python";
  if (lower.endsWith(".ts") || lower.endsWith(".tsx")) return "typescript";
  if (lower.endsWith(".js") || lower.endsWith(".jsx") || lower.endsWith(".mjs")) return "javascript";
  if (lower.endsWith(".json")) return "json";
  if (lower.endsWith(".css")) return "css";
  if (lower.endsWith(".html") || lower.endsWith(".htm")) return "html";
  if (lower.endsWith(".md")) return "markdown";
  if (lower.endsWith(".yml") || lower.endsWith(".yaml")) return "yaml";
  if (lower.endsWith(".sql")) return "sql";
  if (lower.endsWith(".toml")) return "toml";
  if (lower.endsWith(".sh") || lower.endsWith(".ps1")) return "shell";
  return "text";
}

/**
 * Lightweight, zero-dependency line tokenizer that emits safe plain-text tokens
 * for React JSX rendering (never uses dangerouslySetInnerHTML).
 */
export function tokenizeLine(line: string, language: string): SyntaxToken[] {
  if (!line) return [{ kind: "plain", text: " " }];

  const isPy = language === "python";
  const isJs = language === "typescript" || language === "javascript";
  const isHashComment = isPy || language === "yaml" || language === "toml" || language === "shell";
  const isSlashComment = isJs || language === "css" || language === "sql";
  const keywords = isPy ? PY_KEYWORDS : isJs ? JS_KEYWORDS : null;

  const tokens: SyntaxToken[] = [];
  let i = 0;
  const n = line.length;

  const push = (kind: SyntaxTokenKind, text: string) => {
    if (!text) return;
    const last = tokens[tokens.length - 1];
    if (last && last.kind === kind) {
      last.text += text;
    } else {
      tokens.push({ kind, text });
    }
  };

  while (i < n) {
    const ch = line[i];

    // Comments
    if (isHashComment && ch === "#") {
      push("comment", line.slice(i));
      break;
    }
    if (isSlashComment && ch === "/" && line[i + 1] === "/") {
      push("comment", line.slice(i));
      break;
    }
    if (language === "sql" && ch === "-" && line[i + 1] === "-") {
      push("comment", line.slice(i));
      break;
    }

    // Python / TS decorators at line indentation
    if ((isPy || isJs) && ch === "@" && i === line.search(/\S/)) {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_.]/.test(line[j])) j++;
      push("decorator", line.slice(i, j));
      i = j;
      continue;
    }

    // Strings (single/double/backtick)
    if (ch === '"' || ch === "'" || (isJs && ch === "`")) {
      const quote = ch;
      let j = i + 1;
      // Handle triple quote start on single line
      if (isPy && line[j] === quote && line[j + 1] === quote) {
        const end = line.indexOf(quote.repeat(3), j + 2);
        if (end !== -1) {
          push("string", line.slice(i, end + 3));
          i = end + 3;
        } else {
          push("string", line.slice(i));
          break;
        }
        continue;
      }
      while (j < n) {
        if (line[j] === "\\" && j + 1 < n) {
          j += 2;
          continue;
        }
        if (line[j] === quote) {
          j++;
          break;
        }
        j++;
      }
      push("string", line.slice(i, j));
      i = j;
      continue;
    }

    // Numbers
    if (/[0-9]/.test(ch) && (i === 0 || !/[A-Za-z0-9_]/.test(line[i - 1]))) {
      let j = i + 1;
      while (j < n && /[0-9._xXa-fA-FeE]/.test(line[j])) j++;
      push("number", line.slice(i, j));
      i = j;
      continue;
    }

    // Identifiers / keywords / types
    if (/[A-Za-z_]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_]/.test(line[j])) j++;
      const word = line.slice(i, j);
      if (keywords?.has(word)) {
        push("keyword", word);
      } else if (BUILTINS.has(word)) {
        push("builtin", word);
      } else if (/^[A-Z][A-Za-z0-9_]*$/.test(word) && word.length > 1) {
        push("type", word);
      } else {
        push("plain", word);
      }
      i = j;
      continue;
    }

    push("plain", ch);
    i++;
  }

  return tokens;
}

export function extractDocstringHint(source: string | null | undefined): string | null {
  if (!source) return null;
  const lines = source.split("\n");
  for (let i = 1; i < Math.min(lines.length, 8); i++) {
    const trimmed = lines[i].trim();
    if (!trimmed) continue;
    if (trimmed.startsWith('"""') || trimmed.startsWith("'''")) {
      const q = trimmed.slice(0, 3);
      const rest = trimmed.slice(3);
      const endIdx = rest.indexOf(q);
      if (endIdx !== -1) return rest.slice(0, endIdx).trim();
      const collected = [rest];
      for (let j = i + 1; j < Math.min(lines.length, i + 8); j++) {
        const l = lines[j].trim();
        const close = l.indexOf(q);
        if (close !== -1) {
          if (close > 0) collected.push(l.slice(0, close));
          break;
        }
        collected.push(l);
      }
      return collected.join(" ").trim() || null;
    }
    break;
  }
  return null;
}
