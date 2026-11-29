const pptxgen = require("pptxgenjs");
const { applyTheme } = require("/Users/anuragdhiman/.claude/skills/synced/8dd38385-99a6-488c-a049-62819cb71fce_8646511f-e55b-4b20-8956-16c55f130c83/pptx/scripts/apply_theme.js");

const THEME = {
  name: "Marico GT AI",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "11201B", lt1: "FFFFFF", dk2: "1A4D3E", lt2: "F3F1EC",
    accent1: "1A4D3E", accent2: "3D7A63", accent3: "E8A33D",
    accent4: "C4553B", accent5: "7A8B84", accent6: "D8E3DD",
    hlink: "1A4D3E", folHlink: "7A8B84",
  },
};
const INK="11201B", GREEN="1A4D3E", MID="3D7A63", GOLD="E8A33D",
      RED="C4553B", LIGHT="F3F1EC", MUTED="7A8B84", PALE="D8E3DD", W="FFFFFF";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";            // 13.3 x 7.5
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.author = "Anurag Dhiman";
pres.title = "AI-Powered General Trade Telecalling";

// ---------- layouts ----------
pres.defineSlideMaster({
  title: "DARK", background: { color: INK },
  objects: [
    { text: { text: "Marico x IIT Madras  |  AI-Powered General Trade Telecalling",
      options: { x:0.6, y:6.95, w:9, h:0.3, fontSize:9, color:MUTED, isTextBox:true, margin:0 } } },
    { placeholder: { options:{ name:"title", type:"title", x:0.6, y:0.5, w:12.1, h:1.0,
      fontSize:36, bold:true, color:W, align:"left", valign:"middle" }, text:"" } },
  ],
  slideNumber: { x:12.25, y:6.95, fontSize:9, color:MUTED },
});
pres.defineSlideMaster({
  title: "LIGHT", background: { color: W },
  objects: [
    { text: { text: "Marico x IIT Madras  |  AI-Powered General Trade Telecalling",
      options: { x:0.6, y:6.95, w:9, h:0.3, fontSize:9, color:MUTED, isTextBox:true, margin:0 } } },
    { placeholder: { options:{ name:"title", type:"title", x:0.6, y:0.45, w:12.1, h:0.85,
      fontSize:32, bold:true, color:GREEN, align:"left", valign:"middle" }, text:"" } },
  ],
  slideNumber: { x:12.25, y:6.95, fontSize:9, color:MUTED },
});

pres.addSection({ title: "Solution" });
pres.addSection({ title: "Scalability" });

const card = (s,{x,y,w,h,fill,line}) => s.addShape(pres.ShapeType.roundRect,
  { x,y,w,h, rectRadius:0.07, fill:{color:fill}, line: line?{color:line,width:1}:{type:"none"},
    objectName:`card-${x}-${y}` });
const T = (s,t,o) => s.addText(t, Object.assign({ isTextBox:true, margin:0 }, o));

/* ===================== 1. TITLE ===================== */
let s = pres.addSlide({ masterName:"DARK", sectionTitle:"Solution" });
s.addShape(pres.ShapeType.rect,{x:0,y:0,w:13.33,h:7.5,fill:{color:INK},objectName:"bg"});
T(s,"An AI sales rep that cannot sell\nwhat the distributor does not have",
  {x:0.8,y:1.45,w:11.5,h:1.9,fontSize:40,bold:true,color:W,lineSpacing:46,fontFace:"Cambria"});
s.addShape(pres.ShapeType.rect,{x:0.82,y:3.55,w:0.9,h:0.045,fill:{color:GOLD},objectName:"rule"});
T(s,"The language model runs the conversation. It is never allowed to decide a commercial fact.",
  {x:0.8,y:3.85,w:10.6,h:0.5,fontSize:16,color:PALE,italic:true});
const stats=[["50,000","hostile calls, 0 violations"],["17","deterministic tools"],
             ["10","retailer languages"],["INR 5.32","blended cost per call"]];
stats.forEach(([n,l],i)=>{
  const x=0.8+i*3.0;
  card(s,{x,y:4.85,w:2.72,h:1.25,fill:"1B2F27"});
  T(s,n,{x:x+0.22,y:5.0,w:2.3,h:0.52,fontSize:25,bold:true,color:GOLD});
  T(s,l,{x:x+0.22,y:5.54,w:2.3,h:0.45,fontSize:10.5,color:MUTED});
});
T(s,[{text:"Live demo  ",options:{bold:true,color:GOLD}},
      {text:"claude.ai/artifact/Q5xvHtNzqm74SxAhsdW1WL",options:{color:PALE}},
      {text:"      Code  ",options:{bold:true,color:GOLD}},
      {text:"github.com/Anurag9Dhiman/Case-Study",options:{color:PALE}}],
  {x:0.8,y:6.18,w:11,h:0.3,fontSize:11});
T(s,"Anurag Dhiman  ·  Marico x IIT Madras Build Challenge",
  {x:0.8,y:6.5,w:11,h:0.3,fontSize:10.5,color:MUTED});
s.addNotes("Thesis: reliability is the product. A prompt-only agent sells out-of-stock goods live on a demo call. Ours structurally cannot.");

/* ===================== 2. THE DATA ===================== */
s = pres.addSlide({ masterName:"LIGHT", sectionTitle:"Solution" });
s.addText("What the supplied data actually says",{placeholder:"title"});
T(s,"We audited the workbook before writing a line of code. Four findings shaped the entire design.",
  {x:0.6,y:1.3,w:12.1,h:0.35,fontSize:13,color:MUTED});
const traps=[
 ["01","The brief's own demo call is non-compliant",
  "The illustrative \"Sharma ji\" script is R001 Sharma Traders - and R001.Do_Not_Call_Flag = Yes. The script also quotes a Parachute 500 ml purchase history that R001 does not have.",RED],
 ["02","Cross-sell hints are a trap, not an instruction",
  "R042, R046 and R056 are pointed at a cross-sell their own distributor holds zero units of. 14 more are stock-constrained. Piping that column into a prompt pitches dead stock.",RED],
 ["03","Stated preference is not revealed preference",
  "For 32 of 100 retailers a brand in Preferred_Brands never appears in their purchase history. R001 \"prefers\" Nihar and has never bought it.",GOLD],
 ["04","\"10 boxes\" is deliberately unanswerable",
  "MOQ is 1 for all 20 SKUs and no case-pack conversion exists anywhere. The only correct behaviour is to ask. We never invent a 12-per-case factor.",GOLD],
];
traps.forEach(([n,h,b,c],i)=>{
  const x=0.6+(i%2)*6.25, y=1.85+Math.floor(i/2)*2.45;
  card(s,{x,y,w:5.95,h:2.2,fill:LIGHT});
  s.addShape(pres.ShapeType.ellipse,{x:x+0.3,y:y+0.28,w:0.46,h:0.46,fill:{color:c},objectName:`dot${i}`});
  T(s,n,{x:x+0.3,y:y+0.37,w:0.46,h:0.3,fontSize:11,bold:true,color:W,align:"center"});
  T(s,h,{x:x+0.92,y:y+0.28,w:4.75,h:0.5,fontSize:14.5,bold:true,color:GREEN});
  T(s,b,{x:x+0.92,y:y+0.85,w:4.75,h:1.15,fontSize:11,color:INK,lineSpacing:15});
});
s.addNotes("This slide proves we read the data. The DNC trap on the brief's own demo retailer is the memorable one.");

/* ===================== 3. ARCHITECTURE ===================== */
s = pres.addSlide({ masterName:"DARK", sectionTitle:"Solution" });
s.addText("Solution architecture",{placeholder:"title"});
T(s,"One boundary does the work: the model proposes, the deterministic layer rules.",
  {x:0.6,y:1.35,w:12.1,h:0.35,fontSize:13,color:MUTED});
const band=(y,h,fill,name)=>s.addShape(pres.ShapeType.roundRect,
  {x:1.5,y,w:10.3,h,rectRadius:0.06,fill:{color:fill},line:{type:"none"},objectName:name});
band(1.95,0.78,"1B2F27","b1");
T(s,"RETAILER  ·  two-way voice",{x:1.8,y:2.16,w:4,h:0.36,fontSize:12.5,bold:true,color:PALE});
T(s,"Browser mic + speaker (demo)   ->   telephony in production",
  {x:7.0,y:2.18,w:4.6,h:0.33,fontSize:10.5,color:MUTED,align:"right"});
band(2.88,0.78,"1B2F27","b2");
T(s,"SPEECH LAYER  ·  STT / TTS",{x:1.8,y:3.09,w:4.5,h:0.36,fontSize:12.5,bold:true,color:PALE});
T(s,"Web Speech API  ->  Sarvam AI / Deepgram / ElevenLabs",
  {x:6.6,y:3.11,w:5.0,h:0.33,fontSize:10.5,color:MUTED,align:"right"});
band(3.81,0.86,"24413A","b3");
T(s,"CONVERSATION LAYER  ·  Gemini | Groq | Claude",{x:1.8,y:4.06,w:5.6,h:0.36,fontSize:12.5,bold:true,color:W});
T(s,"language, empathy, objections, read-back  ·  either vendor, one interface",
  {x:6.3,y:4.09,w:5.3,h:0.33,fontSize:10.5,color:PALE,align:"right"});
// authority boundary
s.addShape(pres.ShapeType.rect,{x:1.5,y:4.86,w:10.3,h:0.035,fill:{color:GOLD},objectName:"boundary"});
T(s,"AUTHORITY BOUNDARY  -  no commercial fact crosses upward unverified",
  {x:1.5,y:4.93,w:10.3,h:0.3,fontSize:10,bold:true,color:GOLD,align:"center"});
band(5.3,0.86,"1A4D3E","b4");
T(s,"DETERMINISTIC TOOL LAYER  ·  17 tools",{x:1.8,y:5.44,w:5.4,h:0.36,fontSize:12.5,bold:true,color:W});
T(s,"resolve_sku · resolve_quantity · check_stock · set_order_line · confirm_order",
  {x:5.9,y:5.78,w:5.7,h:0.3,fontSize:9.5,color:PALE,align:"right"});
const feet=[["Decision engine","priority · basket · cross-sell"],
            ["Order state machine","read-back gated confirmation"],
            ["Mock OMS","structured record + audit trail"]];
feet.forEach(([h,b],i)=>{
  const x=1.5+i*3.5;
  card(s,{x,y:6.3,w:3.3,h:0.62,fill:"1B2F27"});
  T(s,h,{x:x+0.2,y:6.38,w:2.95,h:0.26,fontSize:11,bold:true,color:GOLD});
  T(s,b,{x:x+0.2,y:6.63,w:2.95,h:0.24,fontSize:9,color:MUTED});
});
s.addNotes("Walk the boundary. Everything above is judgement; everything below is fact. Stock, price, SKU, quantity and order state are code, not prompt.");

/* ===================== 4. STACK ===================== */
s = pres.addSlide({ masterName:"LIGHT", sectionTitle:"Solution" });
s.addText("Technology stack and key integrations",{placeholder:"title"});
const rows=[
 ["Voice I/O","Web Speech API (demo) -> Sarvam AI, Deepgram, ElevenLabs","Pluggable interface; Sarvam covers all 10 Indic languages in the data"],
 ["Language model","Gemini 3.5 Flash  ·  Groq and Claude as failover","Three licensed platforms, one interface; model chosen on measured latency"],
 ["Conversation","17-tool loop + speech audit on every turn","Every number the agent says is checked against the tool result it came from"],
 ["Business logic","Deterministic Python decision engine","Commercial authority never sits in a prompt"],
 ["Data","Supplied workbook -> typed repository","One source of truth; as-of date pinned to the stock snapshot"],
 ["Integration","OMS sink: idempotent, retried, outbox on failure","A confirmed order is never lost - losing one is worse than refusing it"],
];
T(s,"LAYER",{x:0.75,y:1.4,w:2.2,h:0.26,fontSize:9.5,bold:true,color:MUTED});
T(s,"CHOICE",{x:3.1,y:1.4,w:4.3,h:0.26,fontSize:9.5,bold:true,color:MUTED});
T(s,"WHY",{x:7.6,y:1.4,w:5.1,h:0.26,fontSize:9.5,bold:true,color:MUTED});
rows.forEach(([a,b,c],i)=>{
  const y=1.70+i*0.80;
  if(i%2===0) s.addShape(pres.ShapeType.rect,{x:0.6,y,w:12.1,h:0.74,fill:{color:LIGHT},line:{type:"none"},objectName:`r${i}`});
  T(s,a,{x:0.75,y:y+0.14,w:2.2,h:0.46,fontSize:12.5,bold:true,color:GREEN});
  T(s,b,{x:3.1,y:y+0.11,w:4.3,h:0.52,fontSize:11,color:INK,lineSpacing:14});
  T(s,c,{x:7.6,y:y+0.11,w:5.1,h:0.52,fontSize:11,color:MUTED,lineSpacing:14});
});
T(s,"Licensed platforms: Google Gemini, Groq and Anthropic Claude.  Every layer is swappable without touching the business logic.",
  {x:0.6,y:6.52,w:12.1,h:0.3,fontSize:10,italic:true,color:MID});
s.addNotes("Run scripts/demand_report.py live if they ask - it prints the per-distributor reorder list. Be explicit that we do NOT extrapolate the 7.7 lakh to 5 lakh retailers; the claim is the mechanism, not the multiple. Emphasise swappability: the speech layer is behind one interface, so Sarvam replaces the browser API without touching logic.");

/* ===================== 5. LOGIC + RELIABILITY ===================== */
s = pres.addSlide({ masterName:"LIGHT", sectionTitle:"Solution" });
s.addText("Business logic, and the evidence it works",{placeholder:"title"});
card(s,{x:0.6,y:1.4,w:6.5,h:5.3,fill:LIGHT});
T(s,"The five decisions",{x:0.95,y:1.62,w:5.8,h:0.36,fontSize:16,bold:true,color:GREEN});
const dec=[
 ["When to call","Hard do-not-call gate, then  0.5 x overdue-ratio + 0.3 x order-value + 0.2 x fill-rate. 18 of 100 retailers are overdue today."],
 ["What to recommend","Replenishment basket ranked by days-since-order over the retailer's own reorder cycle."],
 ["How much","max(last, monthly avg) x clamp(days/freq, 0.75, 1.5), capped at 50% of distributor stock."],
 ["When to cross-sell","One per call, after replenishment, only if the distributor has stock. Refusal is never re-pitched."],
 ["When to escalate","Human requested, commercial terms, disputed complaint, out of scope, or low confidence."],
];
dec.forEach(([h,b],i)=>{
  const y=2.08+i*0.92;
  s.addShape(pres.ShapeType.ellipse,{x:0.95,y:y+0.06,w:0.2,h:0.2,fill:{color:GOLD},objectName:`d${i}`});
  T(s,h,{x:1.3,y:y,w:5.4,h:0.3,fontSize:12.5,bold:true,color:GREEN});
  T(s,b,{x:1.3,y:y+0.3,w:5.4,h:0.56,fontSize:10.5,color:INK,lineSpacing:13.5});
});
card(s,{x:7.4,y:1.4,w:5.3,h:5.3,fill:GREEN});
T(s,"50,000",{x:7.75,y:1.66,w:4.6,h:0.9,fontSize:50,bold:true,color:GOLD});
T(s,"hostile tool calls fuzzed against the authority layer. Zero invariant violations. No API key, half a minute.",
  {x:7.75,y:2.54,w:4.6,h:0.62,fontSize:11,color:PALE,lineSpacing:13});
const inv=["Out-of-stock SKU can never enter an order",
  "Order can never exceed available stock",
  "Box vs piece clarified, never guessed",
  "Vague quantity never inferred",
  "Edit after read-back forces a fresh read-back",
  "No confirmation without an explicit read-back",
  "Pricing uses billing price, never MRP",
  "Cross-sell suppressed when stock is zero",
  "DNC retailers never enter the call list",
  "A confirmed order can never be edited",
  "A confirmed order is never lost if the OMS is down",
  "Every spoken number is traced to a tool result"];
inv.forEach((t,i)=>{
  const y=3.10+i*0.262;
  T(s,"+",{x:7.78,y,w:0.22,h:0.26,fontSize:11,bold:true,color:GOLD});
  T(s,t,{x:8.06,y:y+0.01,w:4.35,h:0.26,fontSize:9.5,color:W});
});
T(s,"It found two real bugs the examples missed: a tool that crashed instead of refusing, and a confirmed order that stayed editable.",
  {x:7.75,y:6.20,w:4.6,h:0.44,fontSize:9,italic:true,color:PALE,lineSpacing:11});
s.addNotes("The final round runs UNSEEN scenarios, so the claim that matters is a property, not a demo. We fuzz random hostile tool-call sequences against the exact surface the model touches and assert nine invariants after every call. It found two real bugs: set_order_line(units=inf) crashed instead of refusing, and a confirmed order was still mutable - which is exactly the 'actually add one more' surprise. The Call_Scenarios sheet has a Pass_Criteria column - effectively the marking scheme. We turned it into a test suite. The 15 guardrails run with no API key because the guarantees live in the tool layer, not in prompt obedience. During the live run Google rate-limited us 429 on three models and shed load with 503; the failover layer absorbed 36 incidents and every scenario still passed. Full record in docs/VALIDATION.md.");

/* ===================== 6. SCALE: CAPACITY ===================== */
s = pres.addSlide({ masterName:"DARK", sectionTitle:"Scalability" });
s.addText("Scaling to 5 lakh outlets a day",{placeholder:"title"});
T(s,"The engineering problem is concurrency, not intelligence. The numbers are modest.",
  {x:0.6,y:1.35,w:12.1,h:0.35,fontSize:13,color:MUTED});
const big=[["1.5 M","call-minutes per day","at 3 min average handling time"],
           ["3,125","concurrent calls","across an 8-hour compliant window"],
           ["4,062","telephony ports","including 1.3x retry and ring headroom"]];
big.forEach(([n,l,sub],i)=>{
  const x=0.6+i*4.12;
  card(s,{x,y:1.9,w:3.9,h:1.75,fill:"1B2F27"});
  T(s,n,{x:x+0.3,y:2.12,w:3.3,h:0.68,fontSize:36,bold:true,color:GOLD});
  T(s,l,{x:x+0.3,y:2.82,w:3.3,h:0.3,fontSize:12.5,bold:true,color:W});
  T(s,sub,{x:x+0.3,y:3.12,w:3.3,h:0.4,fontSize:10,color:MUTED});
});
T(s,"How we get there",{x:0.6,y:3.95,w:6,h:0.35,fontSize:17,bold:true,color:W});
const how=[
 ["Stateless call workers","Each call is an isolated session object. Horizontal scale is a replica count, not a redesign."],
 ["Campaign queue + dialer","Priority score decides who is called; the preferred calling window decides when. DNC filtered at enqueue."],
 ["Snapshot to live ATP","Replace the stock snapshot with an available-to-promise call and a soft reservation held through read-back."],
 ["Model + vendor routing","~70% simple replenishment on Flash-Lite, complex negotiation on Flash. Quota is metered per model, so the router treats model capacity as a pool and fails over across it - and across vendors."],
];
how.forEach(([h,b],i)=>{
  const x=0.6+(i%2)*6.25, y=4.45+Math.floor(i/2)*1.18;
  T(s,h,{x,y,w:5.9,h:0.3,fontSize:12.5,bold:true,color:GOLD});
  T(s,b,{x,y:y+0.3,w:5.9,h:0.72,fontSize:10.5,color:PALE,lineSpacing:14});
});
s.addNotes("3,125 concurrent lines is a mid-size contact centre, not a moonshot. The hard part is ATP accuracy and language quality, not raw capacity.");

/* ===================== 7. SCALE: LANGUAGE & GEOGRAPHY ===================== */
s = pres.addSlide({ masterName:"LIGHT", sectionTitle:"Scalability" });
s.addText("Scaling across geographies and languages",{placeholder:"title"});
T(s,"The dataset already spans 10 languages. Language is a configuration, not a rewrite.",
  {x:0.6,y:1.3,w:12.1,h:0.35,fontSize:13,color:MUTED});
card(s,{x:0.6,y:1.8,w:6.0,h:2.35,fill:LIGHT});
T(s,"Languages in the supplied base",{x:0.95,y:2.0,w:5.3,h:0.32,fontSize:14,bold:true,color:GREEN});
const langs=[["Hindi",30],["Tamil",15],["Gujarati",10],["Marathi",10],["Telugu",10],
             ["Kannada",5],["Malayalam",5],["Bengali",5],["Odia",5],["Assamese",5]];
langs.forEach(([l,n],i)=>{
  const x=0.95+(i%2)*2.72, y=2.42+Math.floor(i/2)*0.32;
  T(s,l,{x,y,w:1.6,h:0.28,fontSize:10.5,color:INK});
  T(s,`${n}%`,{x:x+1.6,y,w:0.6,h:0.28,fontSize:10.5,bold:true,color:MID,align:"right"});
});
card(s,{x:6.85,y:1.8,w:5.85,h:2.35,fill:LIGHT});
T(s,"What each new language needs",{x:7.2,y:2.0,w:5.2,h:0.32,fontSize:14,bold:true,color:GREEN});
["A validated STT / TTS voice pair",
 "A translated prompt pack and brand lexicon",
 "A 50-call scenario eval set in that language",
 "A native-speaker review of 20 recorded calls"].forEach((t,i)=>{
  const y=2.48+i*0.4;
  s.addShape(pres.ShapeType.ellipse,{x:7.22,y:y+0.06,w:0.17,h:0.17,fill:{color:GOLD},objectName:`l${i}`});
  T(s,t,{x:7.55,y,w:4.9,h:0.33,fontSize:11,color:INK});
});
T(s,"Rollout: prove the loop, then widen it",{x:0.6,y:4.4,w:8,h:0.38,fontSize:17,bold:true,color:GREEN});
const waves=[
 ["Wave 1","Pilot","1 distributor, 2 languages","~500 outlets","Prove order accuracy and retailer acceptance"],
 ["Wave 2","State","1 state, 4 languages","~50,000 outlets","Prove the dialer, ATP integration and escalation desk"],
 ["Wave 3","Multi-state","6 languages","~2 lakh outlets","Prove per-language quality holds at volume"],
 ["Wave 4","National","10+ languages","5 lakh / day","Steady-state operations"],
];
waves.forEach(([w,n,d,o,g],i)=>{
  const x=0.6+i*3.07;
  card(s,{x,y:4.88,w:2.9,h:1.85,fill:i===3?GREEN:LIGHT});
  const fg=i===3?W:GREEN, bd=i===3?PALE:INK, mu=i===3?PALE:MUTED;
  T(s,w,{x:x+0.22,y:5.03,w:2.5,h:0.26,fontSize:9.5,bold:true,color:i===3?GOLD:MID});
  T(s,n,{x:x+0.22,y:5.28,w:2.5,h:0.32,fontSize:15,bold:true,color:fg});
  T(s,o,{x:x+0.22,y:5.62,w:2.5,h:0.28,fontSize:12,bold:true,color:i===3?GOLD:GREEN});
  T(s,d,{x:x+0.22,y:5.9,w:2.5,h:0.28,fontSize:10,color:mu});
  T(s,g,{x:x+0.22,y:6.18,w:2.5,h:0.48,fontSize:9.5,color:bd,lineSpacing:12});
});
s.addNotes("Each wave has an exit criterion, not a date. We do not widen until per-language call quality is reviewed by native speakers.");

/* ===================== 8. ECONOMICS ===================== */
s = pres.addSlide({ masterName:"DARK", sectionTitle:"Scalability" });
s.addText("What it costs, and what it unlocks",{placeholder:"title"});
T(s,"Full model and assumptions are in scripts/economics.py - every input is editable.",
  {x:0.6,y:1.35,w:12.1,h:0.35,fontSize:13,color:MUTED});
card(s,{x:0.6,y:1.9,w:6.0,h:2.6,fill:"1B2F27"});
T(s,"Cost per call",{x:0.95,y:2.1,w:5.3,h:0.32,fontSize:14,bold:true,color:W});
[["Flash-Lite route  (~70%)","INR 4.96",MID],
 ["Flash route  (~30%)","INR 6.15",MID],
 ["Blended AI agent","INR 5.32",GOLD],
 ["Human telecaller","INR 20.66",MUTED]].forEach(([l,v,c],i)=>{
  const y=2.52+i*0.40;
  T(s,l,{x:0.95,y,w:3.6,h:0.3,fontSize:11.5,color:i===2?W:PALE,bold:i===2});
  T(s,v,{x:4.55,y,w:1.7,h:0.3,fontSize:13,bold:true,color:c,align:"right"});
});
T(s,"74% lower cost per call",{x:0.95,y:4.12,w:5.3,h:0.32,fontSize:14,bold:true,color:GOLD});
card(s,{x:6.85,y:1.9,w:5.85,h:2.6,fill:"1B2F27"});
T(s,"At 5 lakh calls a day",{x:7.2,y:2.1,w:5.2,h:0.32,fontSize:14,bold:true,color:W});
T(s,"INR 80 cr",{x:7.2,y:2.5,w:2.6,h:0.6,fontSize:30,bold:true,color:GOLD});
T(s,"a year to run",{x:7.2,y:3.08,w:2.6,h:0.3,fontSize:11,color:MUTED});
T(s,"INR 273 cr",{x:9.95,y:2.5,w:2.6,h:0.6,fontSize:30,bold:true,color:MUTED});
T(s,"9,100 telecallers",{x:9.95,y:3.08,w:2.6,h:0.3,fontSize:11,color:MUTED});
T(s,"And the half nobody asks for: every refusal is measured. In the supplied 100-retailer book alone, INR 7.7 lakh a month of demand the network cannot fill - 16 hard stock-outs, 651 retailer-SKU lines. A human floor cannot produce this number.",
  {x:7.2,y:3.5,w:5.2,h:0.92,fontSize:10,color:PALE,lineSpacing:13});
T(s,"From prototype to production",{x:0.6,y:4.78,w:8,h:0.35,fontSize:17,bold:true,color:W});
const road=[["Live ATP + soft reservation","Replace the snapshot; hold stock through read-back"],
            ["Telephony + consent","Cloud telephony, DNC registry sync, call recording and retention"],
            ["Per-language eval harness","Native-speaker review gates every language release"],
            ["Supervisor console","Human escalation desk, live barge-in, daily quality sampling"]];
road.forEach(([h,b],i)=>{
  const x=0.6+i*3.07;
  T(s,`0${i+1}`,{x,y:5.3,w:2.9,h:0.26,fontSize:10,bold:true,color:GOLD});
  T(s,h,{x,y:5.56,w:2.9,h:0.5,fontSize:11.5,bold:true,color:W,lineSpacing:14});
  T(s,b,{x,y:6.08,w:2.9,h:0.7,fontSize:9.5,color:MUTED,lineSpacing:12});
});
s.addNotes("Close on the non-cost benefits: consistency, logged objections, and demand signal from out-of-stock requests.");

(async () => {
  await pres.writeFile({ fileName: "Marico_AI_Telecalling.pptx" });
  await applyTheme("Marico_AI_Telecalling.pptx", THEME);
  console.log("deck written");
})();
