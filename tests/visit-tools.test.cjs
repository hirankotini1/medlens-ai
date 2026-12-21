const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const js = fs.readFileSync('patient_website/app.js', 'utf8');
const code = (start,end) => {
    const i = js.indexOf(start), j = js.indexOf(end, i);
    assert.ok(i >= 0 && j > i);
    return js.slice(i,j);
};
let opened, file, notice;
const context = vm.createContext({
    URLSearchParams, TextEncoder, Blob,
    window: { open: url => { opened = new URL(url); } },
    URL: { createObjectURL: blob => { file = blob; return 'blob:visit'; } },
    setTimeout() {}, confirm: text => { notice = text; return true; },
    document: {createElement: () => ({click() {}, remove() {}}), body: {appendChild() {}}}
});
vm.runInContext(code('function visitTimes(', 'window.shareAppointmentWhatsApp =') +
    code('function opdState(', 'function paintOpdBoard(') +
    code('function portalServices(', 'function openServiceFinder('), context);

vm.runInContext(code('function reportRows(', 'function renderReportLibrary(') +
    code('function visitState(', 'function visitAction(') +
    code('function reminderCalendar(', 'function schedulePillReminders(') +
    code('function linkedVisit(', 'function clearEncounter('), context);
const pairs = context.reportRows({report_data:{A:{value:1,unit:'g'}, B:0, C:{value:5,unit:'G'}, Age:12}},
    {report_data:{A:{value:0,unit:'g'}, B:1, C:{value:5,unit:'g'}, D:2}});
assert.equal(pairs.length,4);
assert.equal(pairs[0].change,'-1 g');
assert.equal(pairs[1].change,'Unit missing');
assert.equal(pairs[2].change,'Different units');
assert.equal(pairs[3].from,'—');
const start = new Date('2026-04-01T00:00:00Z');
const reminders = context.reminderCalendar('2026-04-02',['08:00','19:05'],7,start);
assert.match(reminders,/DTSTART:20260402T023000Z/);
assert.match(reminders,/DTSTART:20260402T133500Z/);
assert.equal(reminders.split('RRULE:FREQ=DAILY;COUNT=7').length,3);
assert.equal(context.reminderCalendar('2026-04-02',['08:00','08:00'],7,start),null);
assert.equal(context.reminderCalendar('2026-04-01',['01:00'],7,start),null);
assert.equal(context.reminderCalendar('2026-04-02',['18:00'],0,start),null);
const patient = {patient_id:'P1', appointment_id:'A1', status:'Confirmed', appointment_date:'2026-04-02'};
assert.equal(context.visitState(patient,'2026-04-01'),'Upcoming');
assert.equal(context.visitState({...patient,status:'Cancelled'},'2026-04-01'),'Closed');
assert.equal(context.visitMatches(patient,'p1 A1'),true);
assert.equal(context.linkedVisit([patient],'P1','A1'),patient);
assert.equal(context.linkedVisit([patient],'P2','A1'),null);
assert.equal(context.linkedVisit([patient,{...patient,appointment_id:'A2'}],'P1'),null);
const visit = {appointment_date:'2027-01-04', time_slot:'11:30 AM - 12:00 PM',
    appointment_id:'VISIT-001', doctor_name:'Example, Dr.', department:'Sample',
    token_number:'#A-01', room_number:'103', patient_id:'PRIVATE', access_pin:'SECRET', full_name:'Personal Name'};
const pass = context.appointmentPass(visit);
assert.equal(pass.start, '20270104T060000Z');
assert.equal(pass.end, '20270104T063000Z');
assert.equal(context.appointmentPass({...visit,time_slot:'02:30 PM - 03:00 PM'}).start, '20270104T090000Z');
assert.equal(context.visitTimes({...visit,appointment_date:'2027-02-30'}),null);
assert.equal(context.visitTimes({...visit,time_slot:'invalid'}), null);
context.openGoogleCalendarSync(visit);
assert.equal(opened.searchParams.get('dates'),pass.start + '/' + pass.end);
assert.doesNotMatch(decodeURIComponent(opened.href), /SECRET|PRIVATE|Personal/);
context.shareAppointmentWhatsApp(visit);
assert.doesNotMatch(notice, /SECRET|PRIVATE|Personal/);
assert.equal(opened.searchParams.get('text'),pass.message);
assert.match(pass.message,/Room 103/);

const item = {...visit,queue_position:3};
const data = {queue:[item]};
assert.equal(context.focusedToken(data,'a01',''),item);
assert.equal(context.focusedToken(data,'a',''),null);
assert.equal(context.focusedToken({queue:[item,item]},'a01',''),null);
assert.match(context.queueNotice(item,false),/2 waiting ahead/);
assert.doesNotMatch(context.queueNotice(item,true),/waiting ahead/);
assert.match(context.queueNotice({...item,queue_position:1},false),/Next in line/);
assert.match(context.queueNotice({...item,queue_position:null,status:'Completed'},false),/completed/);
for (const hospital of [true,false]) {
    const services = context.portalServices(hospital);
    assert.equal(context.findServices(services,'token queue').length,1);
    assert.equal(context.findServices(services,'staff desk').length,Number(hospital));
}
context.downloadAppointmentIcs(visit);
file.text().then(text => {
    assert.match(text,/DTSTART:20270104T060000Z\r\nDTEND:20270104T063000Z/);
    assert.match(text,/TRIGGER:-PT30M/);
    assert.doesNotMatch(text,/SECRET|PRIVATE|Personal/);
    console.log('Calendar times, pass privacy, token tracking and service search passed.');
}).catch(error => { console.error(error); process.exitCode = 1; });
