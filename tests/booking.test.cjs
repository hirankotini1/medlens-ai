const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync('patient_website/app.js', 'utf8');
for (const page of ['patient_website/index', 'hospital_website/index',
    'disease_prediction/frontend/index', 'disease_prediction/frontend/hospital']) {
    const html = fs.readFileSync(page + '.html', 'utf8');
    const ids = Array.from(html.matchAll(/\sid="([^"]+)"/g), match => match[1]);
    assert.equal(ids.length, new Set(ids).size, page);
    assert.equal(ids.includes('admin-reg-age'), page.includes('hospital'));
}

const fields = new Map();
function field(id) {
    if (!fields.has(id)) fields.set(id, { replaceChildren() {}, style: {}, value: '', querySelectorAll: () => [] });
    return fields.get(id);
}
const requests = [];
let reply;
const submit = { innerHTML: 'Book' };
const form = { reportValidity: () => true, querySelector: () => submit, reset() {} };
const event = { currentTarget: form, preventDefault() {} };
const storage = { removeItem() {}, getItem() { return null; } };
const context = vm.createContext({
    clearReportSession() {}, localStorage: storage, sessionStorage: storage, document: { getElementById: field, querySelector: () => null },
    currentAuth: { token: 'example', role: 'patient' }, window: { AVENQRA_PORTAL_MODE: 'patient' },
    apiUrl: path => path, safeJson: async () => reply, allPatients: [],
    fetch: async (path, options) => { requests.push({ path, options }); return { ok: true }; },
    showToast: () => {}, updateReceptionistHeroStats() {}, loadReceptionistPatients() {}, loadPublicPatients() {}
});
function section(start, end) {
    const i = source.indexOf(start);
    const j = source.indexOf(end, i);
    assert.ok(i >= 0 && j > i, start);
    return source.slice(i, j);
}
vm.runInContext(section('let lastRegisteredAppointment', 'function printAppointmentSlip') +
    section('function clearSessionAuth', 'let isBackendOnline') +
    section('function handlePatientLogout', 'async function fetchAndRenderPatientReports'), context);
async function check() {
    const values = { 'full-name': 'Example', phone: '1234567890', age: '45', gender: 'Female',
        doctor: 'Example Doctor', date: '2099-12-10', 'time-slot': '10 AM', department: 'Cardiology' };
    for (const [key, value] of Object.entries(values)) field('reg-' + key).value = value;
    reply = { appointment: { patient_id: 'P1', appointment_id: 'A1', token_number: '#A-05', room_number: '12' } };
    await Promise.all([context.handlePatientRegistrationSubmit(event), context.handlePatientRegistrationSubmit(event)]);
    assert.equal(requests.length, 1);
    assert.equal(requests[0].path, '/api/appointments/register');
    assert.equal(JSON.parse(requests[0].options.body).age, 45);
    assert.equal(field('slip-patient-pin').textContent, 'Use your existing PIN');
    assert.match(field('slip-apt-id').textContent, /A1.*#A-05.*Room 12/);
    assert.equal(submit.disabled, false);
    context.closeAppointmentSuccessModal();
    context.window.AVENQRA_PORTAL_MODE = 'hospital';
    reply = { patient_id: 'P2', appointment_id: 'A2', pin: '1234' };
    await context.handlePatientRegistrationSubmit(event);
    assert.equal(requests[1].path, '/api/operations/patients');
    assert.equal(field('slip-patient-pin').textContent, '1234');
    context.handlePatientLogout();
    assert.equal(requests[2].path, '/api/auth/logout');
    assert.equal(requests[2].options.headers.Authorization, 'Bearer example');
    assert.equal(context.currentAuth.token, null);
    console.log('Portal IDs, booking, duplicate submission, confirmation and logout passed.');
}
check().catch(error => { console.error(error); process.exitCode = 1; });
