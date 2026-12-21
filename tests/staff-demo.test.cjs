const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const js = fs.readFileSync('hospital_website/app.js', 'utf8');
const html = fs.readFileSync('hospital_website/index.html', 'utf8');
const nodes = new Map();
function element() {
    return {
        style: {}, children: [],
        replaceChildren() { this.children = []; },
        setAttribute(name, value) { this[name] = value; },
        append(...children) { this.children.push(...children); },
        showModal() { this.open = true; },
        close() { this.open = false; },
        focus() { this.focused = true; }
    };
}
function byId(id) {
    assert.ok(html.includes('id="' + id + '"'), id);
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
}
const ctx = vm.createContext({
    document: {getElementById: byId, createElement: element},
    staffAuth: Object.freeze({token: null}),
    switchView(view) { assert.equal(view, 'operations'); }
});
vm.runInContext(js.slice(js.indexOf('function maskStaffPassword()'), js.indexOf('function handleStaffLogout()')), ctx);
vm.runInContext(js.slice(js.indexOf('function quickLaunchStaffRole'), js.indexOf('window.quickLaunchStaffRole =')), ctx);
const buttons = [...html.matchAll(/(?:fillStaffDemo|quickLaunchStaffRole)\([^)]*\)/g)];
const roles = new Set();
for (const [call] of buttons) {
    const [, id] = call.match(/\('([\w]+)'\)$/);
    roles.add(id);
    byId('staff-login-password').value = 'unsent';
    byId('staff-login-error').textContent = 'Old error';
    vm.runInContext(call, ctx);
    assert.equal(byId('staff-demo-desk').open, true);
    assert.equal(byId('staff-login-error').textContent, '');
    assert.equal(byId('staff-login-password').value, '');
    const rows = byId('staff-demo-tasks').children;
    assert.equal(rows.length, 3);
    rows[0].children[1].onclick();
    assert.match(byId('staff-demo-progress').textContent, /^1 of 3/);
    rows[0].children[1].onclick();
    assert.match(byId('staff-demo-progress').textContent, /^0 of 3/);
    byId('staff-demo-signin').onclick();
    assert.equal(byId('staff-demo-desk').open, false);
    assert.equal(byId('staff-login-id').value, id);
    assert.equal(byId('staff-login-password').focused, true);
}
assert.equal(roles.size, 6);
console.log(buttons.length, 'shortcuts across six roles passed without network or session access');
