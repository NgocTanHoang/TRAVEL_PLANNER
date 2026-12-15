#!/usr/bin/env node
"use strict";

const fs = require("fs");
const path = require("path");
const { walk, loadConfig, ignoredPath, stackForFile, blankComments, blankTemplateComments, commentStack, stringLiterals, dartRawQuote } = require("./detect.js");

const BRACE_LIMIT = 4000;

const KINDS = [
  ["link", "links"],
  ["field", "fields"],
  ["handler", "handlers"],
  ["testid", "test ids"],
  ["id", "ids"],
  ["route", "routes"],
  ["file", "files"],
];

const usage = `Usage:
  node record.js [paths...]           record the wiring before a treatment
  node record.js --check [paths...]   check that nothing recorded went missing
Options:
  --file <path>   where the record lives (default .unslop-anything/wiring.json)
  --json          print the result as JSON`;

// index just past the ")" matching the "(" at `at`, or -1; bounded so hostile input cannot stall record
function closeParen(text, at) {
  let depth = 0;
  let quote = "";
  for (let i = at; i < text.length && i < at + 4000; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === "\\") i++;
      else if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'" || ch === "`") {
      quote = ch;
    } else if (ch === "(") {
      depth++;
    } else if (ch === ")" && --depth === 0) {
      return i + 1;
    }
  }
  return -1;
}

function callee(expression) {
  let body = expression
    .trim()
    .replace(/^async\s+/, "")
    .replace(/^(?:\([^()]*\)|[A-Za-z_$][\w$]*)\s*=>\s*\{?\s*/, "")
    .replace(/^function\s*\w*\s*\([^()]*\)\s*\{\s*/, "")
    .replace(/^\{\s*/, "");
  // #1626: a leading e.preventDefault(); or event.stopPropagation(); on the handler's own
  // parameter is not the work the handler does, so name the call after it. Alone, it is still named.
  const param = /^(?:async\s+)?(?:function\s*\w*\s*)?\(\s*([A-Za-z_$][\w$]*)|^(?:async\s+)?([A-Za-z_$][\w$]*)\s*=>/.exec(expression.trim());
  const event = param && (param[1] || param[2]);
  if (event && event !== "function") {
    const cancel = new RegExp(`^${event.replace(/\$/g, "\\$")}\\??\\.(?:preventDefault|stopPropagation)(?:\\?\\.)?\\s*\\(\\s*\\)\\s*(?:;\\s*|\\n\\s*)(?=[^\\s}])`);
    for (let lead; (lead = cancel.exec(body)); ) {
      body = body.slice(lead[0].length);
    }
  }
  // #1556: a Swift handler wraps its call in try/await and often a Task,
  // so strip those prefixes to reach the call itself
  for(let prev = ""; prev !== body; ) {
    prev = body;
    body = body
      .replace(/^(?:(?:await|return|void|try)\s+|try[?!]\s*)+/, "")
      .replace(/^Task(?:\.detached)?\s*(?:\([^()]*\))?\s*\{\s*/, "");
  }
  // #1555: a conditional body names the call inside it, not the if: { if (enabled) { vm.open() } }
  while (/^if\s*\(/.test(body)) {
    const end = closeParen(body, body.indexOf("("));
    if (end === -1) break;
    body = body.slice(end).replace(/^\s*(?:\{\s*)?/, "").replace(/^return(?:@[A-Za-z_$][\w$]*)?\s*;\s*/, "").replace(/^(?:await|return|void)\s+/, "");
  }
  // #1412: a Kotlin method reference keeps its method, vm::save and ::logOut
  const ref = /^((?:[A-Za-z_$][\w$.]*)?::[A-Za-z_$][\w$]*)/.exec(body);
  if(ref) {
    return ref[1];
  }

  const m = /^[!]?\s*([A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)*)/.exec(body);
  return m ? m[1].replace(/\?\./g, ".") : null;
}

function valueAfter(code, at) {
  const rest = code.slice(at);
  const quoted = /^\s*(["'`])([\s\S]*?)\1/.exec(rest);
  if (quoted) return quoted[2];
  if (/^\s*\{/.test(rest)) {
    const open = at + rest.indexOf("{");
    let depth = 0;
    for (let i = open; i < code.length && i < open + BRACE_LIMIT; i++) {
      if (code[i] === "{") depth++;
      else if (code[i] === "}" && --depth === 0) return code.slice(open + 1, i);
    }
    return null;
  }
  const bare = /^\s*((?:[A-Za-z_$][\w$.]*)?::[A-Za-z_$][\w$]*|[A-Za-z_$][\w$.]*)/.exec(rest);
  return bare ? bare[1] : null;
}

// #1560: Pair braces once so unclosed Button actions do not rescan each other.
function braceEnds(code) {
  const ends = new Map();
  const opens = [];
  for (let i = 0; i < code.length; i++) {
    if (code[i] === "{") opens.push(i);
    else if (code[i] === "}" && opens.length) {
      const open = opens.pop();
      if (i - open < BRACE_LIMIT) ends.set(open, i);
    }
  }
  return ends;
}

// #1622: braceEnds for template expressions: a quote inside braces opens a JS string, so the
// `}` in onclick={() => alert("}")} does not end the expression. Text outside braces is prose,
// where quotes mean nothing. One pass; a quote with no closer is read as a plain character.
function expressionBraceEnds(code) {
  const ends = new Map();
  const opens = [];
  const unclosed = {};
  for (let i = 0; i < code.length; i++) {
    const ch = code[i];
    if (ch === "{") opens.push(i);
    else if (ch === "}" && opens.length) {
      const open = opens.pop();
      if (i - open < BRACE_LIMIT) ends.set(open, i);
    } else if (opens.length && (ch === '"' || ch === "'" || ch === "`") && !(i >= (unclosed[ch] ?? Infinity))) {
      let j = i + 1;
      while (j < code.length && code[j] !== ch) j += code[j] === "\\" ? 2 : 1;
      if (j >= code.length) unclosed[ch] = i;
      else i = j;
    }
  }
  return ends;
}

// valueAfter stops at a Dart closure's parameter list, so read past it here (issue #1355)
function closureBody(code, at) {
  const head = /^\([^()]*\)\s*(?:async\s*)?(?:=>|\{)\s*/.exec(code.slice(at, at + 200));
  if (!head) {
    return null;
  }

  return code.slice(at + head[0].length, at + 200);
}

function routeTagProps(code, from, prop = "path") {
  // the whole attribute name: `data-name=` is not `name=` (issue #1632)
  const before = new RegExp(String.raw`(?:^|\s)(?:v-bind:|:)?${prop}\s*=\s*$`);
  let top = "";
  let depth = 0;
  let q = "";
  let keepQ = false;
  let keepBrace = false;

  for(let i = from; i < code.length; i++) {
    const ch = code[i];
    if(q) {
      if(keepQ) top += ch;
      if(ch === "\\") {
        if(keepQ && i + 1 < code.length) top += code[i + 1];
        i++;
        continue;
      }

      if(ch === q) {
        q = "";
        keepQ = false;
      }

      continue;
    }

    if(ch === '"' || ch === "'" || ch === "`") {
      keepQ = (depth === 0 && before.test(top)) || keepBrace;
      if(keepQ) top += ch;
      q = ch;
      continue;
    }

    if(ch === "{") {
      if(depth === 0) {
        keepBrace = before.test(top);
      }

      if(keepBrace) top += ch;
      depth++;
      continue;
    }

    if(ch === "}") {
      if(depth > 0) {
        depth--;
        if(keepBrace) {
          top += ch;
          if(depth === 0) keepBrace = false;
        } else if(depth === 0) {
          // JSX allows `component={Home}name="Home"`: keep the props apart once the value is dropped
          top += " ";
        }
      }

      continue;
    }

    if(depth === 0) {
      if(ch === ">") {
        return { top, end: i };
      }

      top += ch;
    } else if(keepBrace) {
      top += ch;
    }
  }

  return null;
}

function extract(text, file) {
  const stack = stackForFile(file);
  if (!stack) return [];
  const code = blankComments(blankTemplateComments(text, file), commentStack(file, stack), file);
  const items = [];
  const starts = [0];
  for (let i = 0; i < code.length; i++) if (code[i] === "\n") starts.push(i + 1);
  const lineOf = (index) => {
    let lo = 0;
    let hi = starts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (starts[mid] <= index) lo = mid;
      else hi = mid - 1;
    }
    return lo + 1;
  };
  const add = (kind, value, index) => {
    const v = String(value || "").trim();
    if (v && v.length <= 200 && !/\$\{|\{\{/.test(v)) items.push({ kind, value: v, line: lineOf(index) });
  };
  const each = (re, fn) => {
    const g = new RegExp(re.source, re.flags.includes("g") ? re.flags : `${re.flags}g`);
    for (let m; (m = g.exec(code)); ) {
      fn(m);
      if (m[0] === "") g.lastIndex++;
    }
  };

  each(/(?<![\w:-])(?:href|to|routerLink|:href|:to|v-bind:href|v-bind:to)\s*=\s*\{?\s*["'`]([^"'`\s{}]+)["'`]/, (m) => add("link", m[1], m.index));
  each(/(?<![\w:-])(?:v-bind:|:)(?:href|to)\s*=\s*(?:"\s*'([^'\s{}]+)'\s*"|'\s*"([^"\s{}]+)"\s*')/, (m) => add("link", m[1] ?? m[2], m.index));
  // a bound [routerLink] value starting with `[` is Angular's array form, read below (issue #1623)
  each(/(?<![\w:-])\[routerLink\]\s*=\s*\{?\s*["'`]([^"'`\s{}[][^"'`\s{}]*)["'`]/, (m) => add("link", m[1], m.index));
  // #1623: [routerLink]="['/orders', id]" links to its first quoted segment
  each(/(?<![\w:-])\[routerLink\]\s*=\s*["']\s*\[\s*["'`]([^"'`\s{}]+)["'`]/, (m) => add("link", m[1], m.index));
  each(/(?:\b(?:navigate|navigateByUrl|navigateTo)|(?<![\w$])(?:\$?\w*[Rr]outer|navigation|history)\s*\??\.\s*(?:push|replace))\s*\(\s*\[?\s*["'`]([^"'`\s]+)["'`]/, (m) => add("link", m[1], m.index));
  each(/\bnavigate\s*\(\s*\{\s*to\s*:\s*["'`]([^"'`\s]+)["'`]/, (m) => add("link", m[1], m.index));
  each(/(?<![\w$.])redirect\s*\(\s*["'`](\/[^"'`\s]*)["'`]/, (m) => add("link", m[1], m.index));
  each(/(?<![\w$])(?:\$?\w*[Rr]outer|navigation|history)\s*\??\.\s*(?:push|replace)\s*\(\s*\{\s*pathname\s*:\s*["'`]([^"'`\s]+)["'`]/, (m) => add("link", m[1], m.index));

  // SvelteKit's goto, only where it comes from $app/navigation
  if(/["']\$app\/navigation["']/.test(code)) {
    each(/(?<![\w$.])goto\s*\(\s*["'`]([^"'`\s]+)["'`]/, (m) => add("link", m[1], m.index));
  }

  // Flutter's Navigator and go_router (issue #1354)
  if (stack === "dart") {
    each(/(?:\bNavigator\s*\.\s*(?:of\s*\([^()]*\)\s*\.\s*)?(?:pushNamed|pushReplacementNamed|pushNamedAndRemoveUntil|popAndPushNamed|restorablePushNamed)\s*\(\s*(?:\w+\s*,\s*)?|(?<![\w$.])(?:context|GoRouter\s*\.\s*of\s*\(\s*\w+\s*\))\s*\.\s*(?:go|push|pushReplacement|replace)\s*\(\s*)["']([^"'\s]+)["']/, (m) => add("link", m[1], m.index));
  }

  // react-hook-form's Controller, shadcn's FormField, Formik's Field and Ant Design's Form.Item name the field too
  let fieldUnclosed = false;
  let fieldEnd = -1;
  each(/<(?:(?:input|select|textarea|Input|Select|Textarea|TextField|TextInput|Checkbox|Radio|Switch)\b|(?:FormField|Controller|Field|FastField|Form\.Item|a-form-item)\b(?![.-]))/, (m) => {
    if(fieldUnclosed || m.index < fieldEnd) return;

    const tag = routeTagProps(code, m.index + m[0].length, "name");
    if(!tag) {
      fieldUnclosed = true;
      return;
    }

    fieldEnd = tag.end;
    const f = /(?:^|\s)(?:v-bind:|:)?name\s*=\s*(?:\{?\s*["'`]([^"'`]+)["'`]|"\s*'([^']+)'\s*"|'\s*"([^"]+)"\s*')/.exec(tag.top);
    if(f) add("field", f[1] ?? f[2] ?? f[3], m.index);
  });
  each(/(?<![\w-])(?:formControlName|v-model(?:\.[\w]+)?|\[\(ngModel\)\]|bind:value|bind:checked|bind:group)\s*=\s*\{?\s*["'`]?([\w$.[\]]+)/, (m) => add("field", m[1], m.index));
  each(/(?<![\w-])\[formControlName\]\s*=\s*(?:"\s*'([^'\s{}]+)'\s*"|'\s*"([^"\s{}]+)"\s*')/, (m) => add("field", m[1] ?? m[2], m.index));
  each(/\bregister\(\s*["'`]([^"'`]+)["'`]/, (m) => add("field", m[1], m.index));

  // #1628: Qwik's onClick$, Alpine's x-on:click and Livewire's wire:click, as detect's clickable-div reads them.
  // Livewire's own directives (wire:model, wire:key, wire:loading, ...) are not events.
  const wire = String.raw`wire:(?!(?:model|key|loading|target|navigate|ignore|dirty|offline|transition|stream|replace|confirm|show|text|cloak|current|ref|id)(?![\w-]))[a-z][\w.-]*`;
  const handlerNames = String.raw`on[A-Z]\w*\$?|@[a-z][\w.:-]*|v-on:[a-z][\w.-]*|x-on:[a-z][\w.:-]*|${wire}|on:[a-z][\w|]*|\([a-z][\w.]*\)`;
  const handlerAttr = new RegExp(String.raw`(?<![\w.:-])(${stack === "web" ? `${handlerNames}|on[a-z]{4,}` : handlerNames})\s*=\s*`);
  if (stack === "js" || stack === "web") each(handlerAttr, (m) => {
    const value = valueAfter(code, m.index + m[0].length);
    const name = value == null ? null : callee(value);
    if (name) add("handler", `${m[1]} ${name}`, m.index);
  });
  if (stack === "swift" || stack === "kotlin" || stack === "dart") {
    const handler = (label, at, index) => {
      const value = closureBody(code, at) ?? valueAfter(code, at);
      const name = value == null ? null : callee(value.replace(/^\(\)\s*(?:=>|\{)?\s*/, ""));
      if (name && !/^(?:true|false|null|nil)$/.test(name)) add("handler", `${label} ${name}`, index);
    };
    let parenUnclosed = -1;
    // #1433: Compose fields, switches and dialogs take onValueChange, onCheckedChange and onDismissRequest
    // #1557: Flutter's TextFormField and RefreshIndicator take onFieldSubmitted, onSaved and onRefresh
    // #1555: Compose rows take Modifier.clickable { ... }, and combinedClickable takes onLongClick
    each(/\b(onTapGesture|onLongPressGesture|onPressed|onTap|onLongPress|onChanged|onSubmitted|onFieldSubmitted|onSaved|onRefresh|onClick|onLongClick|clickable|onValueChange|onCheckedChange|onDismissRequest|action)\b\s*[:=]?\s*(?=[{A-Za-z_(]|::)/, (m) => {
      let at = m.index + m[0].length;
      if (m[1] === "clickable" || m[1] === "onLongClick") {
        // #1555: clickable is the Modifier call (Modifier.clickable { ... }), not a plain name like a Boolean parameter
        if (m[1] === "clickable" && !/\.\s*$/.test(code.slice(Math.max(0, m.index - 20), m.index))) return;
        if (code[at] === "(" && !/[:=]/.test(m[0])) {
          // skip a balanced argument list, nested parens included, to reach the trailing lambda;
          // the named onClick form is recorded once, as onClick, so clickable leaves it alone
          if (at < parenUnclosed) return;
          const end = closeParen(code, at);
          if (end === -1) parenUnclosed = at + 4000;
          if (end === -1 || (m[1] === "clickable" && /\bonClick\s*=/.test(code.slice(at, end)))) return;
          at = end;
          while (at < code.length && /\s/.test(code[at])) at++;
          if (code[at] !== "{") return;
        } else if (m[1] === "clickable" && code[at] !== "{") {
          return;
        }
      }
      handler(m[1], at, m.index);
    });
    // #1556: SwiftUI's .onSubmit and .refreshable are modifiers, so the dot
    // is required; a plain `let refreshable = ...` is not a handler
    if (stack === "swift") {
      // #1630: UIKit's addTarget(self, action: #selector(logIn), for: ...) and UIBarButtonItem's action:,
      // by method name: #selector(self.logIn) and #selector(resetPassword(_:)) record logIn and resetPassword
      each(/\baction\s*:\s*#selector\s*\(\s*(?:[A-Za-z_]\w*\s*\.\s*)*([A-Za-z_]\w*)/, (m) => add("handler", `action ${m[1]}`, m.index));
      let ends;
      each(/\.\s*(onSubmit|refreshable)\b\s*(?=[{(])/, (m) => {
        const at = m.index + m[0].length;
        if (code[at] !== "{") return handler(m[1], at, m.index);
        ends ??= braceEnds(code);
        const end = ends.get(at);
        const name = end === undefined ? null : callee(code.slice(at + 1, end));
        if (name && !/^(?:true|false|null|nil)$/.test(name)) add("handler", `${m[1]} ${name}`, m.index);
      });
    }
  }

  // #1411: SwiftUI's Button("Save") { ... } and Button { ... } label: pass the action as a trailing closure
  if(stack === "swift") {
    let ends;
    each(/\bButton\s*(\((?:[^()]|\([^()]*\))*\))?\s*(?=\{)/, (m) => {
      if(m[1] && /\baction\s*:/.test(m[1])) {
        return;
      }

      ends ??= braceEnds(code);
      const open = m.index + m[0].length;
      const end = ends.get(open);
      if(end === undefined) return;
      const name = callee(code.slice(open + 1, end));
      if(name) {
        add("handler", `action ${name}`, m.index);
      }
    });
  }

  each(/(?<![\w-])(?:data-testid|data-test-id|data-test|data-cy|testID|testId)\s*=\s*\{?\s*["'`]([^"'`]+)["'`]/, (m) => add("testid", m[1], m.index));
  each(/\b(?:accessibilityIdentifier|testTag)\s*(?:\(\s*"([^"]+)"|=\s*"([^"]+)")/, (m) => add("testid", m[1] ?? m[2], m.index));
  each(/\b(?:Key|ValueKey)\(\s*["']([^"']+)["']\s*\)/, (m) => add("testid", m[1], m.index));

  // where a form posts is wiring too: <form action="/login">, <button formAction="/save">
  if(stack === "js" || stack === "web") {
    each(/(?<![\w:.-])(?:action|formAction|formaction)\s*=\s*\{?\s*["'`]([^"'`\s{}#][^"'`\s{}]*)["'`]/, (m) => add("link", m[1], m.index));
    each(/(?<![\w:.-])(?:v-bind:|:)(?:action|formAction|formaction)\s*=\s*(?:"\s*'([^'\s{}#][^'\s{}]*)'\s*"|'\s*"([^"\s{}#][^"\s{}]*)"\s*')/, (m) => add("link", m[1] ?? m[2], m.index));
  }

  if (stack === "web" || stack === "js") each(/(?<![\w:.-])id\s*=\s*\{?\s*["'`]([^"'`\s{}$]+)["'`]/, (m) => add("id", m[1], m.index));

  // #1622: HTML also allows an unquoted value (href=/orders), which runs to whitespace or `>`.
  // Each tag is walked attribute by attribute, stepping over quoted values and framework syntax
  // ((input)="...", [prop]="...", {...props}), so a script's `let href=url;` is never read as one.
  // A value holding a template expression (`{url}`, `/users/{{id}}`, `user${id}`) is skipped
  // whole rather than recorded by its prefix.
  if (stack === "web") {
    // no prototype, so `constructor=x` or `toString=x` is not read as a kind
    const kinds = Object.assign(Object.create(null), { href: "link", action: "link", formaction: "link", id: "id" });
    for (const name of ["data-testid", "data-test-id", "data-test", "data-cy", "testid"]) kinds[name] = "testid";
    const fieldTags = new Set(["input", "select", "textarea"]);
    const noClose = {};
    let ends;
    const skipBraces = (at) => {
      ends ??= expressionBraceEnds(code);
      const end = ends.get(at);
      return end === undefined ? -1 : end + 1;
    };
    const tagStart = /<([A-Za-z][\w:.-]*)(?=[\s/>])/g;
    for (let m; (m = tagStart.exec(code)); ) {
      const tag = m[1].toLowerCase();
      let i = tagStart.lastIndex;
      while (i < code.length) {
        while (i < code.length && /[\s/]/.test(code[i])) i++;
        if (i >= code.length || code[i] === ">" || code[i] === "<") break;
        if (code[i] === "{") {
          i = skipBraces(i);
          if (i < 0) break;
          continue;
        }
        const nameStart = i;
        while (i < code.length && !/[\s"'`<>=/{};]/.test(code[i])) i++;
        // a quote, `=`, `;` or `}` where a name should be: this is not markup
        if (i === nameStart) break;
        const name = code.slice(nameStart, i).toLowerCase();
        let j = i;
        while (j < code.length && /\s/.test(code[j])) j++;
        if (code[j] !== "=") continue;
        j++;
        while (j < code.length && /\s/.test(code[j])) j++;
        const q = code[j];
        if (q === '"' || q === "'" || q === "`") {
          const close = j < (noClose[q] ?? Infinity) ? code.indexOf(q, j + 1) : -1;
          if (close < 0) {
            noClose[q] = Math.min(noClose[q] ?? Infinity, j);
            break;
          }
          i = close + 1;
          continue;
        }
        if (q === "{") {
          i = skipBraces(j);
          if (i < 0) break;
          continue;
        }
        const valueStart = j;
        while (j < code.length && !/[\s>]/.test(code[j])) j++;
        i = j;
        const value = code.slice(valueStart, j);
        const kind = name === "name" ? (fieldTags.has(tag) ? "field" : null) : kinds[name];
        if (!kind || /[{}"'`<]/.test(value) || (kind === "id" && value.includes("$"))) continue;
        if ((name === "action" || name === "formaction") && value.startsWith("#")) continue;
        add(kind, value, nameStart);
      }
      // what the walk read belongs to this tag: a `<` inside a value starts no tag
      if (i > tagStart.lastIndex) tagStart.lastIndex = i;
    }
  }

  // #1636: an Android XML layout declares its view ids (@+id/x or @id/x) and android:onClick methods;
  // an id that is only referenced, like layout_constraintTop_toBottomOf="@id/x", is not a declaration
  if (stack === "xml") {
    each(/(?<![\w:.-])android:id\s*=\s*["']@\+?id\/([\w.]+)["']/, (m) => add("id", m[1], m.index));
    each(/(?<![\w:.-])android:onClick\s*=\s*["']([A-Za-z_]\w*)["']/, (m) => add("handler", `android:onClick ${m[1]}`, m.index));
  }

  // <Route path="..."> and React Navigation's <Stack.Screen name="..."> for any navigator (issue #1632)
  const tagRoutes = (re, prop) => {
    const value = new RegExp(String.raw`(?:^|\s)${prop}\s*=\s*\{?\s*["'\x60]([^"'\x60]*)["'\x60]`);
    let unclosed = false;
    let end = -1;
    each(re, (m) => {
      if(unclosed || m.index < end) return;
      const tag = routeTagProps(code, m.index + m[0].length, prop);
      if(!tag) {
        unclosed = true;
        return;
      }

      end = tag.end;
      const p = value.exec(tag.top);
      if(p) add("route", p[1], m.index);
    });
  };
  tagRoutes(/<Route\b(?=[\s/>])/, "path");
  tagRoutes(/<[A-Za-z_$][\w$]*\.Screen(?=[\s/>])/, "name");
  each(/\bpath\s*:\s*["'`]([^"'`]*)["'`]/, (m) => add("route", m[1], m.index));
  each(/\bcomposable\(\s*(?:route\s*=\s*)?["']([^"']+)["']/, (m) => add("route", m[1], m.index));

  // #1634: Flutter's named route table, MaterialApp(routes: {'/settings': (context) => ...}).
  // Strings are masked first, so builder text can neither start a table nor move its braces,
  // and each map's own entries are walked once, jumping over nested brackets, so the work
  // stays linear however large the table is. Only the map's own string keys count.
  if (stack === "dart" && /\broutes\s*:/.test(code)) {
    const literalAt = new Map();
    const masked = code.split("");
    for (const lit of stringLiterals(code, "dart")) {
      const end = lit.closed ? lit.from + lit.contents.length + (lit.from - lit.start) : lit.from + lit.contents.length;
      literalAt.set(lit.start, { lit, end });
      for (let k = lit.start; k < end; k++) if (masked[k] !== "\n") masked[k] = " ";
    }
    const text = masked.join("");
    const pairs = new Map();
    const opens = [];
    const closer = { "(": ")", "[": "]", "{": "}" };
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (closer[ch]) opens.push(i);
      else if ((ch === ")" || ch === "]" || ch === "}") && opens.length && closer[text[opens[opens.length - 1]]] === ch) pairs.set(opens.pop(), i);
    }
    const table = /\broutes\s*:\s*(?:const\s+)?(?:<[^<>{}]*>\s*)?\{/g;
    for (let m; (m = table.exec(text)); ) {
      const open = m.index + m[0].length - 1;
      const end = pairs.get(open);
      if (end === undefined) continue;
      let entryStart = true;
      for (let i = open + 1; i < end; i++) {
        const found = literalAt.get(i);
        if (found) {
          let j = found.end;
          while (j < end && /\s/.test(text[j])) j++;
          // a raw key (r'/price/$usd') keeps its `$`; an ordinary one interpolates, so it is skipped
          if (entryStart && found.lit.closed && text[j] === ":" && (dartRawQuote(code, i) || !found.lit.contents.includes("$"))) {
            add("route", found.lit.contents, i);
          }
          entryStart = false;
          i = found.end - 1;
        } else if (pairs.has(i)) {
          entryStart = false;
          i = pairs.get(i);
        } else if (text[i] === ",") {
          entryStart = true;
        } else if (!/\s/.test(text[i]) && !(text[i] === "r" && literalAt.has(i + 1))) {
          entryStart = false;
        }
      }
    }
  }

  return items;
}

function collect(targets) {
  const cwd = process.cwd();
  const items = [];
  const files = new Set();
  for (const target of targets) {
    const root = path.resolve(target);
    let stat;
    try {
      stat = fs.statSync(root);
    } catch {
      throw new Error(`Cannot read ${target}`);
    }
    const config = loadConfig(stat.isDirectory() ? root : path.dirname(root));
    for (const file of walk(root, {})) {
      if (ignoredPath(file, config, file)) continue;
      const rel = path.relative(cwd, file).split(path.sep).join("/") || file;
      if (files.has(rel)) continue;
      let text;
      try {
        text = fs.readFileSync(file, "utf8");
      } catch {
        continue;
      }
      files.add(rel);
      items.push({ kind: "file", value: rel, file: rel, line: 1 });
      for (const item of extract(text, file)) items.push({ ...item, file: rel });
    }
  }
  return items;
}

function tally(items) {
  const counts = new Map();
  for (const item of items) {
    const key = `${item.kind}\t${item.value}`;
    if (!counts.has(key)) counts.set(key, { kind: item.kind, value: item.value, at: [] });
    counts.get(key).at.push(`${item.file}:${item.line}`);
  }
  return counts;
}

function summary(items) {
  return KINDS.map(([kind, plural]) => `${items.filter((i) => i.kind === kind).length} ${plural}`).join(", ");
}

function main(argv) {
  // #1558: Accept --file=path like --file path, keeping any further "=" in the path.
  const args = argv.flatMap((arg) => arg.startsWith("--file=") ? ["--file", arg.slice("--file=".length)] : [arg]);
  if (args.includes("--help") || args.includes("-h")) {
    console.log(usage);
    return 0;
  }
  const check = args.includes("--check");
  const json = args.includes("--json");
  let recordFile = path.join(".unslop-anything", "wiring.json");
  const fileAt = args.indexOf("--file");
  if (fileAt !== -1) {
    if (!args[fileAt + 1] || args[fileAt + 1].startsWith("--")) {
      console.error(`Missing value for --file. Pass the path of the wiring record.\n\n${usage}`);
      return 1;
    }
    recordFile = args[fileAt + 1];
    args.splice(fileAt, 2);
  }
  const unknown = args.find((a) => a.startsWith("-") && !["--check", "--json"].includes(a));
  if (unknown) {
    console.error(`Unknown option ${unknown}\n\n${usage}`);
    return 1;
  }
  const targets = args.filter((a) => !a.startsWith("-"));

  if (!check) {
    let items;
    try {
      items = collect(targets.length ? targets : ["."]);
    } catch (e) {
      console.error(e.message);
      return 1;
    }
    if (!items.some((i) => i.kind === "file")) {
      console.error(`No supported source files under ${(targets.length ? targets : ["."]).join(", ")}. Nothing was recorded.`);
      return 1;
    }
    const record = { version: 1, targets: targets.length ? targets : ["."], items };
    fs.mkdirSync(path.dirname(path.resolve(recordFile)), { recursive: true });
    fs.writeFileSync(recordFile, `${JSON.stringify(record, null, 2)}\n`);
    if (json) console.log(JSON.stringify({ recorded: items.length, file: recordFile }));
    else console.log(`Wiring recorded: ${summary(items)}.\nSaved to ${recordFile}. After the treatment, run it again with --check.`);
    return 0;
  }

  let record;
  try {
    record = JSON.parse(fs.readFileSync(recordFile, "utf8"));
  } catch (error) {
    if (error.code === "ENOENT") {
      console.error(`No wiring record at ${recordFile}. Run it without --check before the first edit.`);
    } else if (error instanceof SyntaxError) {
      console.error(`${recordFile} is not valid JSON. Fix it or restore it before checking the wiring.`);
    } else {
      console.error(`Could not read the wiring record at ${recordFile}. ${error.message}`);
    }
    return 1;
  }
  const validTargets = record?.targets === undefined || (Array.isArray(record.targets) && record.targets.every((t) => typeof t === "string"));
  if (!record || typeof record !== "object" || Array.isArray(record) || record.version !== 1 || !Array.isArray(record.items) || !validTargets) {
    console.error(`${recordFile} is not a wiring record, so nothing was checked. Restore it from git or record again before the first edit.`);
    return 1;
  }
  let items;
  try {
    items = collect(targets.length ? targets : record.targets || ["."]);
  } catch (e) {
    console.error(e.message);
    return 1;
  }
  const before = tally(record.items || []);
  const after = tally(items);
  const missing = [];
  for (const [key, entry] of before) {
    const now = after.get(key)?.at.length || 0;
    if (now < entry.at.length) missing.push({ kind: entry.kind, value: entry.value, before: entry.at.length, after: now, was: entry.at });
  }
  if (json) {
    console.log(JSON.stringify({ missing }, null, 2));
    return missing.length ? 2 : 0;
  }
  const kept = KINDS.map(([kind, plural]) => {
    const total = (record.items || []).filter((i) => i.kind === kind).length;
    const lost = missing.filter((m) => m.kind === kind).reduce((n, m) => n + m.before - m.after, 0);
    return `${total - lost}/${total} ${plural}`;
  }).join(", ");
  console.log(`Wiring kept: ${kept}.`);
  if (!missing.length) return 0;
  console.log("\nMissing:");
  for (const m of missing) {
    const count = m.before > 1 ? ` (${m.before - m.after} of ${m.before})` : "";
    console.log(`  ${m.kind.padEnd(8)} ${m.value}${count}   was at ${m.was.slice(0, 3).join(", ")}${m.was.length > 3 ? ", ..." : ""}`);
  }
  console.log("\nRestore each one, or list it in the report under Ask first with the reason it went.");
  return 2;
}

module.exports = { extract, main };

if (require.main === module) process.exitCode = main(process.argv.slice(2));
