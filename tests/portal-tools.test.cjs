const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = fs.readFileSync('patient_website/app.js', 'utf8');
for (const dir of ['hospital_website', 'disease_prediction/frontend']) {
    for (const file of ['app.js', 'style.css']) {
        assert.ok(fs.readFileSync(dir + '/' + file).equals(fs.readFileSync('patient_website/' + file)));
    }
}
const nodes = {};
const get = id => nodes[id] ??= {
    replaceChildren() {}, style: {}, dataset: {}, value: '', classList: { add() {}, toggle() {} },
    addEventListener(name, fn) { this[name] = fn; }, setAttribute() {}, focus() {}
};
const rows = ['Alpha low', 'Beta high', 'Alpha high', 'Beta low'].map(textContent => ({
    textContent, cells: [{ textContent }, {}], querySelectorAll: () => [],
    classList: { toggle(key, value) { this.hidden = value; } }
}));
let refresh;
const table = { tBodies: [{ rows }], dataset: {}, before() {} };
const document = {
    getElementById: get, querySelectorAll: selector => selector.startsWith('table') ? [table] : [],
    createElement: () => ({ querySelector: get })
};
class MutationObserver {
    constructor(fn) { refresh = fn; }
    observe() {}
}
const context = vm.createContext({ document, MutationObserver, alert() {} });
vm.runInContext(
    source.slice(source.indexOf('let selectedAnalyzerFile'), source.indexOf('async function triggerReportExtraction')) +
    source.slice(source.indexOf('let compareFiles'), source.indexOf('async function runReportComparison')) +
    source.slice(source.indexOf('function setupTableSearch()')), context
);
for (const [name, size, ok] of [
    ['a.PDF', 10485760, true], ['a.png', 10485761, false], ['a.csv', 0, false],
    ['a.exe', 5, false], ['a.txt', 1, true]
]) assert.equal(context.validReport({ name, size }), ok);

const file = { name: '<test>.jpg', size: 1500 };
context.setupSelectedAnalyzerFile(file);
assert.equal(get('anl-results-sheet').style.display, 'none');
context.setupAnalyzerDragDrop();
get('cmp-baseline-dropzone').drop({
    preventDefault() {}, stopPropagation() {}, dataTransfer: { files: [file] }
});
assert.equal(get('cmp-baseline-label').textContent, '<test>.jpg (2 KB)');
get('input').value = 'HIGH alpha';
get('input').input();
assert.equal(get('output').textContent, '1 of 4 rows');
assert.equal(rows[2].classList.hidden, false);
refresh();
assert.equal(get('output').textContent, '4 of 4 rows');
console.log('Portal parity, validation, replacement, drop, filtering and refresh passed.');
