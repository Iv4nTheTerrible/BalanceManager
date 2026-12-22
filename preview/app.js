'use strict';
const el = id => document.getElementById(id);
const yen = n => '¥' + n.toLocaleString('en-US');
const day = 86400000;
// Use UTC midnight for calendar arithmetic after finding today's date in Japan.
const today = new Date(new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Tokyo'}).format(new Date()) + 'T00:00:00Z');
const monthStart = offset => new Date(Date.UTC(today.getUTCFullYear(),today.getUTCMonth()+offset,1));
const dateLabel = date => date.toISOString().slice(0,10).replaceAll('-','/');
const names = {
  昼食:'Lunch', 電車代:'Train fare', 書籍:'Books', 食料品:'Groceries', 映画:'Movies',
  カフェ:'Café', 衣服:'Clothes', 教材:'Supplies', 日用品:'Essentials', その他:'Other',
  アルバイト代:'Part-time pay', 携帯料金:'Phone bill'
};
let english = false;
const label = key => english ? names[key] : key;
const seed = [];
// Match the 15 full months in demo.py. Positive amounts represent expenses.
[12,14,16,16,18,20,22,24,26,27,29,31,36,39,45].forEach((budget,i) => {
  const start = monthStart(i-15);
  seed.push({date:start,memo:'アルバイト代',amount:-25000});
  for (const [d,memo,percent] of [
    [2,'食料品',20],[5,'電車代',12],[8,'昼食',5],[11,'書籍',8],[14,'食料品',18],
    [17,'日用品',10],[20,'昼食',5],[23,i%2?'映画':'カフェ',7],[26,i%3?'衣服':'教材',15]
  ]) seed.push({date:new Date(+start+(d-1)*day),memo,amount:budget*10*percent});
});
for (const [memo,amount] of [['昼食',800],['電車代',400],['書籍',1800]]) {
  seed.push({date:today,memo,amount});
}
let entries = seed.slice();
let paid = false;
const sum = rows => rows.reduce((total,row)=>total+row.amount,0);
function averages() {
  const period = el('period').value;
  let start = seed[0].date;
  if (period==='30d') start = new Date(today-29*day);
  else if (period!=='all') {
    const month = monthStart(-Number(period));
    const lastDay = new Date(monthStart(1-Number(period))-day).getUTCDate();
    month.setUTCDate(Math.min(today.getUTCDate(),lastDay)+1);
    start = month;
  }
  const days = (today-start)/day+1;
  const total = sum(entries.filter(t=>t.amount>0 && t.date>=start));
  el('dates').textContent = dateLabel(start)+' – '+dateLabel(today);
  for (const [id,n] of [['daily',1],['weekly',7],['monthly',30]]) {
    el(id).textContent = yen(Math.round(total*n/days));
  }
}
function row(parent, ...cells) {
  const div = document.createElement('div');
  div.className='row';
  for (const [tag,text,color] of cells) {
    const child = document.createElement(tag);
    child.textContent=text;
    if (color) child.style.background=color;
    div.append(child);
  }
  el(parent).append(div);
}
function report() {
  const offset = Number(el('month').value);
  const start = monthStart(offset), end = monthStart(offset+1);
  const rows = entries.filter(t=>t.date>=start && t.date<end).reverse();
  el('history').replaceChildren();
  const groups = new Map();
  for (const {date,memo,amount} of rows) {
    row('history',['small',dateLabel(date).slice(5)],['span',label(memo)],
        ['b',(amount>0?'−':'+')+yen(Math.abs(amount))]);
    if (amount>0) groups.set(memo,(groups.get(memo)||0)+amount);
  }
  const sorted = [...groups].sort((a,b)=>b[1]-a[1]);
  const total = sorted.reduce((s,item)=>s+item[1],0);
  if (sorted.length>5) sorted.push(['その他', sorted.splice(5).reduce((s,item)=>s+item[1],0)]);
  const colors = ['#498ef0','#16af9a','#f3a449','#a988ff','#e77592','#90a0ba'];
  el('legend').replaceChildren();
  let angle = 0;
  const stops = sorted.map(([memo,amount],i)=>{
    const share = amount*100/total;
    row('legend',['i','',colors[i]],['span',label(memo)],['b',yen(amount)],['small',share.toFixed(1)+'%']);
    const from = angle;
    angle+=share;
    return colors[i]+' '+from+'% '+angle+'%';
  });
  el('pie').style.background='conic-gradient('+stops.join(',')+')';
  row('legend',['span',english?'Total':'合計'],['b',yen(total)]);
}
function render() {
  el('balance').textContent=yen(30000-sum(entries));
  el('pay').disabled=paid;
  el('pay').textContent=paid?(english?'Paid':'支払い済み'):(english?'Confirm payment':'支払いを確定');
  const last = entries.at(-1);
  el('status').textContent=entries.length===seed.length?'':label(last.memo)+' '+yen(last.amount)+(english?' added':' を登録しました');
  averages();
  report();
}
function add(memo,amount) {
  entries.push({date:today,memo,amount});
  el('month').value='0';
  render();
}
el('form').onsubmit = event=>{
  event.preventDefault();
  add(el('memo').value,el('amount').valueAsNumber);
};
el('pay').onclick=()=>{
  if (paid) return;
  paid=true;
  add('携帯料金',3000);
};
el('period').onchange=averages;
el('month').onchange=report;
el('reset').onclick=()=>{
  entries=seed.slice();
  paid=false;
  el('form').reset();
  el('memo').selectedIndex=0;
  el('period').value='30d';
  el('month').value='0';
  render();
};
for(let i=0;i<16;i++) el('month').add(new Option(dateLabel(monthStart(-i)).slice(0,7),String(-i)));
for(const key of Object.keys(names).slice(0,9)) el('memo').add(new Option(key,key));
el('language').onclick=()=>{
  english=!english;
  document.documentElement.lang=english?'en':'ja';
  document.title=english?'BalanceManager | Demo':'BalanceManager | 体験版';
  el('language').textContent=english?'日本語':'English';
  for(const node of document.querySelectorAll('[data-en]')) {
    node.dataset.ja ??= node.textContent;
    node.textContent=english?node.dataset.en:node.dataset.ja;
  }
  for(const option of el('memo').options) option.textContent=label(option.value);
  render();
};
render();
