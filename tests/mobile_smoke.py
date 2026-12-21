"""Run with python tests/mobile_smoke.py. Uses local Chrome and synthetic records only."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import tempfile

root_dir = Path(__file__).resolve().parents[1]
chrome = (os.getenv("CHROME_BIN") or shutil.which("google-chrome") or shutil.which("chromium")
                                            or "C:/Program Files/Google/Chrome/Application/chrome.exe")
with tempfile.TemporaryDirectory(prefix="medlens-mobile-") as directory:
    tmp = Path(directory)
    for portal in ['patient','hospital']:
        root=root_dir/(portal+'_website')
        html=(root/'index.html').read_text(encoding='utf8')
        html=re.sub('<link[^>]+>', '',html)
        html=html.replace('<head>',"""<head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src data:"><link href="style.css" rel="stylesheet"><script>window.issues=[];window.onerror=(m,s,l)=>issues.push(String(m)+' '+l); window.fetch=async()=>new Response(JSON.stringify({rooms:{},queue:[],date:'today'}),{status:200});</script>""")
        for f in list(root.glob('*.js'))+[root/'style.css']:
            if f.name!='config.js':shutil.copy(f,tmp/f.name)
        html=html.replace('</body>',"""<script>
document.addEventListener('DOMContentLoaded',async()=>{
const results={issues};const id=x=>document.getElementById(x);
try{
results.width=innerWidth; schedulePillReminders(); const rem=id('reminder-calendar');results.reminders=rem.open&&rem.scrollWidth<=rem.clientWidth;rem.close();
const launcher=document.querySelector('#view-home .service-launch');

launcher.click();const dlg=id('service-finder');const field=dlg.querySelector('input');
field.value='waiting queue';field.oninput();
results.search=dlg.open&&dlg.querySelectorAll('.service-results button').length===1;
dlg.querySelector('.service-results button').click();results.queue=id('opd-queue-modal').open;
renderOpdQueueData({rooms:{},queue:[{token_number:'#A-02',queue_position:2,room_number:'10',department:'General'}],date:'today'});
id('oq-search').value='a02';id('oq-search').oninput();results.position=!!id('oq-mine').textContent;
closeOpdQueueBoardModal();
openMobileNavDrawer();results.drawer=!id('mobile-nav-drawer').inert;closeMobileNavDrawer();
if(id('upcoming-visits')){
renderVisitList([{appointment_id:'A',appointment_date:'2027-01-10',time_slot:'11:30 AM - 12:00 PM',department:'Lab'}]);
const v={appointment_id:'1',patient_id:'TEST',department:'General',doctor_name:'Example',status:'Confirmed',appointment_date:'2099-01-01',time_slot:'11:30 AM - 12:00 PM'};
renderVisitHistory([v]);editVisit(v,'reschedule');const editor=id('visit-editor');results.edit=editor.open && editor.scrollWidth<=editor.clientWidth;editor.close();
const library=id('patient-reports-list-container');const rows=[1,2].map(n=>({report_id:'r'+n,created_at:'2026-01-0'+n,test_category:'test',status:'Finalized',report_data:{test:{value:n,unit:'g'}}}));
renderReportLibrary(library,rows);showRecordedComparison(...rows);const comp=id('record-comparison');results.compare=comp.textContent.includes('+1 g')&&comp.clientWidth>=comp.scrollWidth;comp.close();
results.pass=id('upcoming-visits').querySelectorAll('button').length;
let shared;Object.defineProperty(navigator,'share',{value:({text})=>{shared=text}});
shareVisitPass({appointment_id:'test',appointment_date:'2027-01-10',time_slot:'11:30 AM - 12:00 PM',access_pin:'SECRET',patient_id:'PRIVATE'});
if(!shared||/SECRET|PRIVATE/.test(shared))throw Error('shared data');
openPatientRegistrationModal();results.guest=id('booking-patient').parentElement.hidden && id('booking-patient').value==='new';closePatientRegistrationModal();
results.visible=!!launcher.offsetWidth; results.homeOverflow=document.body.scrollWidth-innerWidth;
window.fetch=async()=>new Response(JSON.stringify({queue:[{token_number:'#A-02',queue_position:3,room_number:'101'}]}));
id('home-token').value='a02';id('home-token-form').requestSubmit();await new Promise(r=>setTimeout(r,50));results.tracked=id('home-tracker').innerText.slice(0,95);id('home-track-stop').click();
openVisitPlanner();results.prep=id('visit-planner').open;id('visit-planner').close();
window.fetch=async()=>new Response(JSON.stringify({appointment:{patient_id:'SYN',appointment_id:'APT-1',token_number:'#A-09',room_number:'101',pin:'TEST'}}));
openPatientRegistrationModal();
const f=id('reg-date').form; const next=f.querySelector('[type=submit]'); document.querySelectorAll('.date-choices button')[2].click(); document.querySelector('.time-choices button').click();next.click();results.details=f.dataset.step;
id('reg-full-name').value='Example';id('reg-phone').value='9999999999';id('reg-age').value='40';id('reg-gender').value='Other';next.click();results.review=f.dataset.step==='2';next.click(); await new Promise(r=>setTimeout(r,70));results.success=!!id('modal-appointment-success').offsetWidth && id('slip-token-number').textContent;
const pin=id('slip-patient-pin');
results.private=!pin.offsetWidth && pin.textContent==='TEST';
document.querySelector('.av-credentials summary').click();
results.reveal=!!pin.offsetWidth;
closeAppointmentSuccessModal();
results.cleared=pin.textContent==='';
Object.assign(currentAuth,{patientId:'TEST',patientName:'Test Name',patientAge:32,patientGender:'Female',token:'synthetic',role:'patient'});
openPatientRegistrationModal();results.self=id('booking-patient').value==='self' && id('reg-full-name').value==='Test Name' && id('reg-full-name').readOnly;
id('booking-patient').value='new';chooseBookingPatient();results.switch=!id('reg-full-name').readOnly && !id('reg-full-name').value;
const modal=id('modal-patient-registration').querySelector('.modal-body');results.overflow=modal.scrollWidth-modal.clientWidth;closePatientRegistrationModal();window.fetch=async url=>new Response(JSON.stringify(String(url).includes('/prescriptions')?[{rx_id:'RX1',created_at:'2026-01-01',doctor_name:'Test',medicines:[{name:'Sample'}]}]:String(url).includes('queue')?{queue:[]}:[]));await openPrescriptionModal();results.rx=id('rx-med-tbody').rows.length===1;closePrescriptionModal();await openTelemedicineModal();results.notes=!id('th-soap-o').textContent && !id('th-transcript-box').textContent;closeTelemedicineModal()
}else{window.fetch=async()=>new Response(JSON.stringify({day:localBookingDate(),visits:[{full_name:'Test',department:'Sample',status:'Confirmed',appointment_date:localBookingDate(),time_slot:'Walk-In'}]}));openDayPlanner();await loadSchedule();const plan=id('day-planner');results.planner=plan.open&&plan.textContent.includes('Mark absent')&&plan.scrollWidth<=plan.clientWidth;plan.close();quickLaunchStaffRole('REC001');results.demo=id('staff-demo-desk').open;id('staff-demo-signin').click();
id('staff-password-toggle').click();if(id('staff-login-password').type!=='text')throw Error('toggle');
id('staff-password-toggle').click();if(id('staff-login-password').type!=='password')throw Error('mask');
let calls=0;window.fetch=()=>{calls++;return new Promise(()=>{})};handleStaffLoginSubmit();handleStaffLoginSubmit();results.loginCalls=calls;}
}catch(e){results.error=e.message}
const out=document.createElement('pre');out.id='test-result';out.textContent=JSON.stringify(results);document.body.append(out);if(parent!==window)parent.postMessage(results,"*")
});</script></body>""")
        page=tmp/(portal+'.html');page.write_text(html,encoding='utf8')
        shell=tmp/'test.html'
        shell.write_text("""<body><script>onmessage=e=>{const p=document.createElement('pre');p.id='test-result';p.textContent=JSON.stringify(e.data);document.body.append(p)}</script>"""+''.join('<iframe width="'+str(w)+'" height="840" src="'+page.name+'"></iframe>' for w in [320,390,768])+'</body>')
        args=[chrome,'--headless','--no-first-run','--disable-background-networking','--disable-gpu','--disable-extensions','--user-data-dir='+str(tmp/'profile'),'--window-size=390,860','--virtual-time-budget=1300','--dump-dom',shell.as_uri()]
        run=subprocess.run(args,capture_output=True,timeout=25,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        m=re.findall(r'<pre id="test-result">(.+?)</pre>',run.stdout.decode(errors='ignore'))
        rows = [json.loads(line) for line in m]
        assert sorted(row['width'] for row in rows) == [320,390,768], rows
        for row in rows:
            assert not row.pop('issues') and 'error' not in row, row
            width = row.pop('width')
            if portal == 'patient':
                assert row.pop('homeOverflow') <= 0 and row.pop('overflow') == 0, row
                assert '2 waiting ahead' in row.pop('tracked'), row
                assert row.pop('details') == '1' and row.pop('success') == 'Token #A-09', row
            else:
                assert row.pop('loginCalls') == 1, row
            assert all(row.values()), (portal,width,row)
            print(portal,width,'passed')
