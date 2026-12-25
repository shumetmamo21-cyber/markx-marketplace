// Where each text of messages/am.json is met (D-157): for every key, the pages whose code
// reads it. Written by the TypeScript compiler's own knowledge of who reads which text, so
// nobody keeps the list by hand; `where-texts.test.ts` says when it is out of date.
//
//   node scripts/where-texts.mjs          writes ../api/scripts/amharic_pages.json
import { writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const web = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
export const OUT = path.join(web, '../api/scripts/amharic_pages.json');

/** `{ "cart.title": ["/cart"], … }`: the routes, as their folders are called. A text that
 * is only read as "one of its group" (the name of a status) has the pages of the group. */
export function pagesOfTexts() {
  const config = ts.getParsedCommandLineOfConfigFile(path.join(web, 'tsconfig.json'), {}, { ...ts.sys, onUnRecoverableConfigFileDiagnostic: (d) => { throw new Error(String(d.messageText)); } });
  const src = path.join(web, 'src') + path.sep;
  const files = config.fileNames.filter((name) => path.resolve(name).startsWith(src) && !/\.test\.tsx?$/.test(name));
  const program = ts.createProgram([...files, path.join(web, 'next-env.d.ts')].filter(ts.sys.fileExists), { ...config.options, incremental: false });
  const checker = program.getTypeChecker();

  /** The key of a property that stands in the messages, or null. */
  const keyOf = (symbol) => {
    for (const declaration of symbol?.declarations ?? []) {
      if (!/\/messages\/(am|en)\.json$/.test(declaration.getSourceFile().fileName)) continue;
      const names = [];
      for (let node = declaration; node; node = node.parent) if (ts.isPropertyAssignment(node)) names.unshift(node.name.text);
      return names.join('.');
    }
    return null;
  };
  const leaves = new Map(); // key -> is it a text itself, or a group
  const readBy = new Map(); // key -> files
  const note = (symbol, file) => {
    const key = keyOf(symbol);
    if (!key) return;
    leaves.set(key, symbol.declarations.some((one) => ts.isPropertyAssignment(one) && ts.isStringLiteral(one.initializer)));
    if (!readBy.has(key)) readBy.set(key, new Set());
    readBy.get(key).add(file);
  };
  const imports = new Map();
  for (const source of program.getSourceFiles()) {
    const file = path.resolve(source.fileName);
    if (!file.startsWith(src)) continue;
    const uses = new Set();
    imports.set(file, uses);
    const visit = (node) => {
      if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier && !node.importClause?.isTypeOnly && !node.isTypeOnly) {
        const to = ts.resolveModuleName(node.moduleSpecifier.text, source.fileName, config.options, ts.sys).resolvedModule?.resolvedFileName;
        if (to && path.resolve(to).startsWith(src)) uses.add(path.resolve(to));
      } else if (ts.isPropertyAccessExpression(node)) {
        note(checker.getSymbolAtLocation(node.name), file);
      } else if (ts.isElementAccessExpression(node)) {
        // t.status[state], t.staffMenu[`group_${key}`]: each text the type allows.
        const holder = checker.getTypeAtLocation(node.expression);
        const index = checker.getTypeAtLocation(node.argumentExpression);
        for (const one of index.isUnion() ? index.types : [index]) if (one.isStringLiteral()) note(checker.getPropertyOfType(holder, one.value), file);
      } else if (ts.isBindingElement(node) && ts.isObjectBindingPattern(node.parent)) {
        const name = node.propertyName ?? node.name;
        if (ts.isIdentifier(name)) note(checker.getPropertyOfType(checker.getTypeAtLocation(node.parent), name.text), file);
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }

  // Which pages load a file, by what each page's own code imports.
  const pagesOf = new Map();
  const app = path.join(src, 'app', '[lang]');
  const loads = (file, seen = new Set()) => {
    if (seen.has(file)) return seen;
    seen.add(file);
    for (const next of imports.get(file) ?? []) loads(next, seen);
    return seen;
  };
  for (const file of imports.keys()) {
    if (!file.startsWith(app) || !/\/(page|layout|error|not-found)\.tsx$/.test(file)) continue;
    const folder = path.dirname(path.relative(app, file)).split(path.sep).filter((part) => part !== '.' && !/^\(.*\)$/.test(part)).join('/');
    const what = path.basename(file, '.tsx');
    // A frame, an error page and "not found" are met on every page around them.
    const route = what === 'page' ? `/${folder}` : `/${folder}${folder ? '/' : ''}*`;
    for (const one of loads(file)) {
      if (!pagesOf.has(one)) pagesOf.set(one, new Set());
      pagesOf.get(one).add(route);
    }
  }
  const out = {};
  for (const [key, by] of [...readBy].sort(([a], [b]) => (a < b ? -1 : 1))) {
    const routes = [...new Set([...by].flatMap((file) => [...(pagesOf.get(file) ?? [])]))].sort();
    if (routes.length) out[leaves.get(key) ? key : `${key}.*`] = routes;
  }
  return out;
}

export const asFile = (pages) => `{\n${Object.entries(pages).map(([key, routes]) => `  ${JSON.stringify(key)}: ${JSON.stringify(routes)}`).join(',\n')}\n}\n`;

if (process.argv[1] === fileURLToPath(import.meta.url)) writeFileSync(OUT, asFile(pagesOfTexts()));
