"""Stylesheet and script shared by every business website (inlined into each page; the theme sets the variables).

The script only adds what real company sites add with JavaScript: the cookie banner, a newsletter popup from the
second page view, the "chat with us" widget, FAQ accordions and the mobile menu. Everything that matters to a task
(contact details, the contact form, tickets) is plain server-rendered HTML."""

CSS = r"""
*{box-sizing:border-box}
[hidden]{display:none!important}
html{-webkit-text-size-adjust:100%}
body{margin:0;font:16px/1.6 var(--font-body);color:var(--ink);background:var(--bg);-webkit-font-smoothing:antialiased}
h1,h2,h3,h4{font-family:var(--font-display);font-weight:var(--h-weight);letter-spacing:var(--h-spacing);line-height:1.18;margin:0 0 .5em;color:var(--ink)}
h1{font-size:clamp(34px,4.6vw,54px)}h2{font-size:clamp(26px,3vw,36px)}h3{font-size:19px}
p{margin:0 0 1em}a{color:var(--brand)}img,svg{display:block}
.wrap{max-width:1160px;margin:0 auto;padding:0 24px}
.sr{position:absolute!important;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.muted{color:var(--muted)}.small{font-size:14px}
.ic{flex:none}

/* buttons */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:13px 22px;border-radius:var(--radius);
  background:var(--brand);color:#fff;font-weight:650;font-size:15.5px;text-decoration:none;border:2px solid var(--brand);
  cursor:pointer;font-family:var(--font-body);line-height:1.2;transition:transform .12s,box-shadow .12s,background .12s}
.btn:hover{background:var(--brand-dark);border-color:var(--brand-dark);box-shadow:0 8px 20px -10px var(--brand)}
.btn-accent{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}
.btn-accent:hover{background:var(--accent);border-color:var(--accent);filter:brightness(.95)}
.btn-ghost{background:transparent;color:var(--brand);border-color:currentColor}
.btn-ghost:hover{background:var(--brand-soft);color:var(--brand-dark)}
.btn-light{background:#fff;border-color:#fff;color:var(--brand-dark)}
.btn-light:hover{background:#fff;border-color:#fff;color:var(--brand)}
.btn-outline-light{background:transparent;border-color:rgba(255,255,255,.7);color:#fff}
.btn-outline-light:hover{background:rgba(255,255,255,.12);border-color:#fff}
.btn-sm{padding:9px 16px;font-size:14.5px}
.link-arrow{display:inline-flex;align-items:center;gap:6px;font-weight:650;text-decoration:none}
.link-arrow:hover{text-decoration:underline}

/* top strip + header */
.topbar{background:var(--brand-dark);color:rgba(255,255,255,.88);font-size:13.5px}
.topbar .wrap{display:flex;gap:22px;align-items:center;justify-content:flex-end;min-height:36px}
.topbar span{display:inline-flex;gap:7px;align-items:center}
.promo-strip{background:var(--accent);color:var(--accent-ink);font-weight:650;font-size:14.5px;text-align:center;padding:9px 16px}
.site-header{position:sticky;top:0;z-index:40;background:var(--bg);border-bottom:1px solid var(--line)}
.site-header .wrap{display:flex;align-items:center;gap:28px;min-height:74px}
.logo{display:flex;align-items:center;gap:11px;text-decoration:none;color:var(--ink);margin-right:auto}
.logo-ini{font-family:var(--font-display);font-weight:700}
.wordmark{font-family:var(--font-display);font-weight:var(--h-weight);font-size:23px;letter-spacing:-.01em;white-space:nowrap}
.wm-tag{margin-left:7px}
.wm-b{color:var(--brand)}
.wm-tag{font-family:var(--font-body);font-size:11.5px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.main-nav{display:flex;gap:6px;align-items:center}
.main-nav a{color:var(--ink);text-decoration:none;font-weight:550;font-size:15.5px;padding:8px 12px;border-radius:8px}
.main-nav a:hover{background:var(--surface);color:var(--brand)}
.main-nav a[aria-current=page]{color:var(--brand);box-shadow:inset 0 -2px 0 var(--brand);border-radius:0}
.menu-btn{display:none;align-items:center;gap:6px;background:transparent;border:1px solid var(--line);border-radius:10px;
  padding:8px 12px;font:600 15px var(--font-body);color:var(--ink);cursor:pointer}
.mobile-nav{display:none}
.H-brand .site-header{background:var(--brand);border-bottom-color:transparent}
.H-dark .site-header{background:var(--brand-dark);border-bottom-color:rgba(255,255,255,.08)}
:is(.H-brand,.H-dark) .site-header .logo,:is(.H-brand,.H-dark) .main-nav a{color:#fff}
:is(.H-brand,.H-dark) .main-nav a:hover{background:rgba(255,255,255,.12);color:#fff}
:is(.H-brand,.H-dark) .main-nav a[aria-current=page]{color:#fff;box-shadow:inset 0 -2px 0 var(--accent)}
:is(.H-brand,.H-dark) .wm-b{color:var(--accent)}:is(.H-brand,.H-dark) .wm-tag{color:rgba(255,255,255,.75)}
:is(.H-brand,.H-dark) .menu-btn{color:#fff;border-color:rgba(255,255,255,.4)}
.H-brand .site-header .logo-mark .a-brand{fill:#fff}.H-brand .site-header .logo-mark .a-white{fill:var(--brand)}
.H-dark .site-header .logo-mark .a-brand{fill:var(--accent)}.H-dark .site-header .logo-mark .a-white{fill:var(--accent-ink)}
:is(.H-brand,.H-dark) .hdr-cta{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}

/* hero variants */
.hero{position:relative;overflow:hidden}
.hero-grid{display:grid;grid-template-columns:1.08fr .92fr;gap:48px;align-items:center;padding:72px 24px 80px}
.eyebrow{display:inline-flex;align-items:center;gap:8px;font-size:13.5px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--brand);margin-bottom:16px}
.eyebrow::before{content:"";width:22px;height:2px;background:var(--accent)}
.lede{font-size:19px;color:var(--muted);max-width:560px}
.hero-ctas{display:flex;gap:12px;flex-wrap:wrap;margin:28px 0 26px}
.trust{display:flex;gap:18px;flex-wrap:wrap;align-items:center;color:var(--muted);font-size:14.5px}
.trust .t{display:inline-flex;gap:7px;align-items:center}
.trust b{color:var(--ink)}
.stars{display:inline-flex;gap:1px}
.hero-art{position:relative}
.hero-svg{width:100%;height:auto;max-width:520px;margin:0 auto}
.L-split .hero{background:linear-gradient(180deg,var(--brand-soft),var(--bg) 92%)}
.L-band .hero{background:radial-gradient(900px 400px at 85% -10%,color-mix(in srgb,var(--accent) 16%,transparent),transparent 60%),
  radial-gradient(700px 380px at 0% 110%,rgba(255,255,255,.08),transparent 60%),var(--brand-dark);color:#fff;text-align:center}
.L-band .hero-grid{grid-template-columns:1fr;padding:84px 24px 150px;justify-items:center}
.L-band .hero h1{color:#fff;max-width:820px}.L-band .lede{color:rgba(255,255,255,.82);margin:0 auto}
.L-band .eyebrow{color:var(--accent)}.L-band .eyebrow::before{background:rgba(255,255,255,.5)}
.L-band .hero-ctas,.L-band .trust{justify-content:center}.L-band .trust{color:rgba(255,255,255,.8)}.L-band .trust b{color:#fff}
.L-band .hero-art{display:none}
.L-band .lift{margin-top:-104px;position:relative;z-index:2}
.L-editorial{--bg:var(--surface)}
.L-editorial .site-header{background:var(--surface)}
.L-editorial .hero-grid{padding:80px 24px 88px}
.L-editorial h1{font-size:clamp(38px,5.2vw,62px)}
.L-editorial .hero h1 em{font-style:normal;background:linear-gradient(transparent 62%,color-mix(in srgb,var(--accent) 45%,transparent) 62%)}
.L-editorial .hero-art{background:var(--brand);border-radius:var(--radius-lg);padding:28px}
.L-editorial .hero-art .a-soft{fill:rgba(255,255,255,.1)}
.L-editorial .section{border-top:1px solid var(--line)}
.L-editorial .card{box-shadow:none}
.L-promo .hero{background:linear-gradient(115deg,var(--brand) 0%,var(--brand-dark) 70%);color:#fff}
.L-promo .hero::after{content:"";position:absolute;right:-120px;top:-80px;width:520px;height:520px;border-radius:50%;
  background:color-mix(in srgb,var(--accent) 13%,transparent)}
.L-promo .hero h1{color:#fff}.L-promo .lede{color:rgba(255,255,255,.85)}.L-promo .eyebrow{color:var(--accent)}
.L-promo .trust{color:rgba(255,255,255,.82)}.L-promo .trust b{color:#fff}
.quick{position:relative;z-index:1;background:#fff;color:var(--ink);border-radius:var(--radius-lg);padding:26px;box-shadow:0 30px 60px -30px rgba(0,0,0,.45)}
.quick h2{font-size:21px;margin-bottom:6px}
.quick ul{list-style:none;margin:16px 0 0;padding:0;display:grid;gap:10px}
.quick a{display:flex;align-items:center;gap:12px;padding:14px 16px;border:1px solid var(--line);border-radius:12px;text-decoration:none;color:var(--ink);font-weight:600}
.quick a:hover{border-color:var(--brand);background:var(--brand-soft)}
.quick .qi{width:36px;height:36px;border-radius:10px;background:var(--brand-soft);color:var(--brand);display:grid;place-items:center}

/* sections */
.section{padding:76px 0}
.section-alt{background:var(--surface)}
.L-editorial .section-alt{background:var(--bg)}
.section-head{max-width:680px;margin:0 0 36px}
.section-head.center{text-align:center;margin-left:auto;margin-right:auto}
.section-head p{color:var(--muted);font-size:17.5px}
.grid{display:grid;gap:22px}
.g2{grid-template-columns:repeat(2,1fr)}.g3{grid-template-columns:repeat(3,1fr)}.g4{grid-template-columns:repeat(4,1fr)}
.card{background:#fff;border:1px solid var(--line);border-radius:var(--radius-lg);padding:26px;box-shadow:0 1px 2px rgba(16,24,40,.04),0 12px 28px -18px rgba(16,24,40,.18)}
.tile{width:48px;height:48px;border-radius:14px;background:var(--brand-soft);color:var(--brand);display:grid;place-items:center;margin-bottom:18px}
.svc h3{margin-bottom:8px}.svc p{color:var(--muted);font-size:15.5px;margin:0}
.chip{display:inline-flex;align-items:center;gap:6px;margin-top:14px;font-size:13px;font-weight:650;color:var(--brand-dark);background:var(--brand-soft);padding:5px 10px;border-radius:999px}
.center-row{display:flex;justify-content:center;margin-top:34px}
.steps{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(3,1fr);gap:26px;counter-reset:s}
.steps li{position:relative;padding-top:58px}
.steps li::before{counter-increment:s;content:counter(s);position:absolute;top:0;left:0;width:42px;height:42px;border-radius:50%;
  background:var(--brand);color:#fff;font:700 18px var(--font-display);display:grid;place-items:center}
.steps li::after{content:"";position:absolute;top:21px;left:54px;right:-14px;height:2px;background:repeating-linear-gradient(90deg,var(--line) 0 8px,transparent 8px 14px)}
.steps li:last-child::after{display:none}
.steps strong{display:block;font-family:var(--font-display);font-size:19px;margin-bottom:6px}
.steps span{color:var(--muted)}
.why{display:grid;grid-template-columns:repeat(3,1fr);gap:22px}
.why .card{display:flex;gap:16px;align-items:flex-start}
.why .tile{margin:0}
.why strong{display:block;font-family:var(--font-display);font-size:18px}
.why span{color:var(--muted);font-size:15px}
.stats{background:var(--brand);color:#fff;border-radius:var(--radius-lg);padding:34px 28px;display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:20px;list-style:none;margin:40px 0 0}
.stats li{display:flex;flex-direction:column}
.stats b{font:700 32px/1.1 var(--font-display)}.stats span{opacity:.82;font-size:14.5px}
.quote{margin:0}
.quote blockquote{margin:12px 0 18px;font-size:17px;line-height:1.55}
.quote .who{display:flex;align-items:center;gap:12px;color:var(--muted);font-size:14.5px}

.avatar{width:40px;height:40px;border-radius:50%;background:var(--brand-soft);color:var(--brand);display:grid;place-items:center;font-weight:700;font-size:14px}
.quote .who b{color:var(--ink);display:block}
.cta-band{background:var(--ink);color:#fff;border-radius:var(--radius-lg);padding:44px;display:flex;gap:24px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.cta-band h2{color:#fff;margin:0 0 6px}.cta-band p{margin:0;color:rgba(255,255,255,.78)}
.L-band .cta-band,.L-promo .cta-band{background:var(--brand-dark)}

/* faq */
.faq{border-top:1px solid var(--line)}
.faq-item{border-bottom:1px solid var(--line)}
.faq-q{width:100%;display:flex;justify-content:space-between;align-items:center;gap:16px;background:none;border:0;padding:18px 2px;
  font:600 16.5px/1.4 var(--font-body);color:var(--ink);text-align:left;cursor:pointer}
.faq-q .ic{transition:transform .15s;color:var(--brand)}
.faq-q[aria-expanded=true] .ic{transform:rotate(180deg)}
.faq-a{padding:0 2px 18px;color:var(--muted)}
.faq-a p{margin:0}
.faq-group{margin-bottom:34px}
.faq-group h2{font-size:22px}

/* inner pages */
.page-hero{background:var(--brand-soft);padding:56px 0 50px}
.page-hero h1{margin-bottom:10px}.page-hero p{color:var(--muted);font-size:18px;max-width:700px;margin:0}
.L-band .page-hero,.L-promo .page-hero{background:var(--brand-dark);color:#fff}
.L-band .page-hero h1,.L-promo .page-hero h1{color:#fff}.L-band .page-hero p,.L-promo .page-hero p{color:rgba(255,255,255,.8)}
.L-editorial .page-hero{background:var(--surface);border-bottom:1px solid var(--line)}
.prose{max-width:760px}.prose p{font-size:17px}
.svc-block{display:grid;grid-template-columns:auto 1fr auto;gap:22px;align-items:start}
.svc-block .tile{margin:0}
.svc-block h2{font-size:24px;margin-bottom:6px}
.svc-block ul{margin:12px 0 0;padding:0;list-style:none;display:grid;gap:6px}
.svc-block li{display:flex;gap:8px;align-items:center;font-size:15px}
.svc-block li .ic{color:var(--brand)}
.svc-side{text-align:right;min-width:190px}
.svc-side .fee{font:700 22px var(--font-display);color:var(--ink)}
.svc-side .muted{font-size:14px;display:block;margin-bottom:12px}
.addon{background:linear-gradient(120deg,var(--brand-soft),#fff);border:1px dashed var(--brand)}
.person{display:flex;gap:16px;align-items:center}
.person .avatar{width:58px;height:58px;font-size:19px;background:var(--brand);color:#fff}
.values .card strong{display:block;font-family:var(--font-display);font-size:18px;margin-bottom:6px}

/* contact */
.contact-grid{display:grid;grid-template-columns:.85fr 1.15fr;gap:28px;align-items:start;padding:48px 24px 76px}
.contact-list{list-style:none;margin:0 0 18px;padding:0;display:grid;gap:14px}
.contact-list li{display:flex;gap:12px;align-items:flex-start;font-size:15.5px;overflow-wrap:anywhere}
.contact-list .tile{width:38px;height:38px;border-radius:10px;margin:0}
.contact-list .k{font-weight:650}
.note{background:var(--surface);border-radius:12px;padding:12px 14px;font-size:14.5px;color:var(--muted);margin:0 0 12px}
.map{border-radius:14px;overflow:hidden;border:1px solid var(--line);height:180px;margin-top:6px}
.map-svg{width:100%;height:100%}
.a-map{fill:#eef1ea}.a-road{stroke:#fff}.a-park{fill:#cfe6c4}.a-block{fill:#e2e5dd}

/* forms */
form .field{margin-bottom:16px}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
label,.label{display:block;font-weight:600;font-size:14.5px;margin-bottom:6px}
.req{color:#c0362c}
.opt{color:var(--muted);font-weight:500}
input[type=text],input[type=email],input[type=search],select,textarea{width:100%;font:16px var(--font-body);color:var(--ink);
  background:#fff;border:1.5px solid #cdd4dc;border-radius:10px;padding:11px 13px;outline:none}
textarea{min-height:130px;resize:vertical}
input:focus,select:focus,textarea:focus{border-color:var(--brand);box-shadow:0 0 0 3px var(--brand-soft)}
.invalid input,.invalid select,.invalid textarea{border-color:#c0362c;background:#fff8f7}
.field-err{display:flex;gap:6px;align-items:flex-start;color:#b42318;font-size:14px;margin:6px 0 0;font-weight:550}
.field-err .ic{margin-top:2px}
.form-alert{display:flex;gap:10px;align-items:flex-start;border-radius:12px;padding:13px 15px;margin:0 0 18px;font-size:15px;font-weight:550}
.form-alert.error{background:#fef3f2;color:#912018;border:1px solid #fecdca}
.form-alert .ic{margin-top:2px}
.robot{display:flex;align-items:center;justify-content:space-between;gap:12px;border:1.5px solid #cdd4dc;border-radius:10px;padding:12px 14px;
  background:#fafbfc;max-width:340px;margin-bottom:6px}
.robot label{display:flex;align-items:center;gap:12px;margin:0;font-weight:600;cursor:pointer}
.robot input{width:24px;height:24px;accent-color:var(--brand);margin:0}
.robot .rb{display:flex;flex-direction:column;align-items:center;font-size:10.5px;color:var(--muted);line-height:1.2}
.robot .rb .ic{color:var(--brand)}
.invalid .robot{border-color:#c0362c}
.form-foot{display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-top:22px}
.form-foot .small{margin:0}

/* success */
.success{max-width:720px;margin:56px auto 80px;text-align:center}
.success .badge{width:72px;height:72px;border-radius:50%;background:#e7f6ee;color:#127a4b;display:grid;place-items:center;margin:0 auto 18px}
.ticket{display:inline-block;font:700 28px var(--font-display);letter-spacing:.02em;color:var(--brand);background:var(--brand-soft);
  padding:8px 18px;border-radius:12px;margin:4px 0 18px}
.success dl{display:grid;grid-template-columns:max-content 1fr;gap:8px 18px;text-align:left;max-width:520px;margin:10px auto 22px;
  background:var(--surface);padding:18px 22px;border-radius:14px}
.success dt{font-weight:650}.success dd{margin:0;color:var(--muted);overflow-wrap:anywhere}
.success .actions{display:flex;gap:12px;justify-content:center;flex-wrap:wrap}

/* help */
.help-search{display:flex;gap:10px;max-width:640px;margin-top:22px}
.help-search input{flex:1;padding:14px 16px;font-size:16.5px;border-radius:12px}
.results{margin:34px 0 0}
.empty{display:flex;gap:16px;align-items:flex-start;background:#fff;border:1px solid var(--line);border-radius:16px;padding:22px}
.empty .tile{margin:0;background:#fff4e5;color:#b54708}
.help-layout{display:grid;grid-template-columns:1fr 330px;gap:40px;align-items:start}
.help-aside{position:sticky;top:96px}
.help-aside h2,.empty h2{font-size:23px}
.chat-head .logo-mark .a-brand,.chat-head .logo-mark .a-brand-dark{fill:#fff}.chat-head .logo-mark .a-white{fill:var(--brand)}

/* footer */
.site-footer{background:#0f1720;color:rgba(255,255,255,.72);margin-top:0;padding:56px 0 26px;font-size:14.5px}
.L-promo .site-footer,.L-band .site-footer{background:var(--brand-dark)}
.site-footer .cols{display:grid;grid-template-columns:1.4fr 1fr 1fr 1.3fr;gap:32px}
.site-footer h2{font:700 13px var(--font-body);letter-spacing:.1em;text-transform:uppercase;color:#fff;margin:0 0 14px}
.site-footer ul{list-style:none;margin:0;padding:0;display:grid;gap:9px}
.site-footer a{color:rgba(255,255,255,.78);text-decoration:none}.site-footer a:hover{color:#fff;text-decoration:underline}
.site-footer .logo{color:#fff;margin-bottom:12px}
.site-footer .logo .wm-tag{color:rgba(255,255,255,.6)}
.site-footer .logo-mark .a-brand{fill:#fff}.site-footer .logo-mark .a-white{fill:var(--brand-dark)}
.site-footer .wm-b{color:var(--accent)}
.foot-contact li{display:flex;gap:9px;align-items:flex-start;overflow-wrap:anywhere}
.legal-line{border-top:1px solid rgba(255,255,255,.12);margin-top:38px;padding-top:20px;display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;font-size:13.5px}
.disclaimer{max-width:760px;color:rgba(255,255,255,.55);font-size:13px;margin-top:14px}

/* svg art */
.a-brand{fill:var(--brand)}.a-brand-dark{fill:var(--brand-dark)}.a-soft{fill:var(--brand-soft)}.a-accent{fill:var(--accent)}
.a-white{fill:#fff}.a-ink{fill:var(--ink)}.a-line{fill:var(--line)}
.a-brand-stroke{stroke:var(--brand)}.a-white-stroke{stroke:#fff}.a-accent-stroke{stroke:var(--accent)}

/* cookie banner */
.cookie{position:fixed;left:16px;right:16px;bottom:16px;z-index:60;max-width:980px;margin:0 auto;background:#fff;color:var(--ink);
  border:1px solid var(--line);border-radius:16px;box-shadow:0 24px 60px -20px rgba(16,24,40,.45);padding:18px 20px;
  display:flex;gap:18px;align-items:center}
.cookie p{margin:0;font-size:14.5px;color:var(--muted)}.cookie p b{color:var(--ink)}
.cookie .acts{display:flex;gap:10px;flex:none}

/* newsletter modal */
.overlay{position:fixed;inset:0;z-index:80;background:rgba(10,16,28,.55);display:grid;place-items:center;padding:20px;overflow-y:auto}
.modal{position:relative;width:min(760px,100%);background:#fff;border-radius:20px;overflow:hidden;display:grid;grid-template-columns:.9fr 1.1fr;
  box-shadow:0 40px 90px -30px rgba(0,0,0,.55)}
.modal-art{background:var(--brand);color:#fff;padding:30px;display:flex;flex-direction:column;justify-content:flex-end;gap:10px;min-height:280px;
  background-image:radial-gradient(260px 200px at 20% 10%,color-mix(in srgb,var(--accent) 55%,transparent),transparent 70%)}
.modal-art .big{font:700 30px/1.1 var(--font-display)}
.modal-body{padding:34px 30px 28px}
.modal-body h2{font-size:25px}
.modal-body p{color:var(--muted);font-size:15.5px}
.modal-x{position:absolute;top:12px;right:12px;width:38px;height:38px;border-radius:50%;border:0;background:rgba(255,255,255,.92);
  display:grid;place-items:center;cursor:pointer;color:var(--ink)}
.nl-form{display:grid;gap:10px;margin-top:6px}
.nothanks{display:block;margin:10px auto 0;background:none;border:0;color:var(--muted);text-decoration:underline;font:500 14.5px var(--font-body);cursor:pointer;padding:6px}

/* chat widget */
.chat-launch{position:fixed;right:22px;bottom:22px;z-index:55;display:inline-flex;align-items:center;gap:9px;background:var(--brand);color:#fff;
  border:0;border-radius:999px;padding:14px 20px;font:650 15.5px var(--font-body);box-shadow:0 14px 34px -12px rgba(0,0,0,.45);cursor:pointer}
.chat-launch .dot{width:9px;height:9px;border-radius:50%;background:#9aa4b2;box-shadow:0 0 0 2px var(--brand)}
.chat-panel{position:fixed;right:22px;bottom:88px;z-index:56;width:360px;max-width:calc(100vw - 32px);max-height:calc(100vh - 120px);overflow:auto;
  background:#fff;border-radius:18px;box-shadow:0 30px 70px -20px rgba(0,0,0,.45);border:1px solid var(--line)}
.chat-head{background:var(--brand);color:#fff;padding:16px 18px;display:flex;align-items:center;gap:12px;position:sticky;top:0}
.chat-head h2{color:#fff;font-size:16.5px;margin:0}
.chat-head .status{font-size:13px;opacity:.85;display:flex;align-items:center;gap:6px}
.chat-head .status::before{content:"";width:8px;height:8px;border-radius:50%;background:#c3cad4}
.chat-x{margin-left:auto;background:rgba(255,255,255,.15);border:0;color:#fff;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;cursor:pointer}
.chat-body{padding:16px 18px 18px}
.bubble{background:var(--surface);border-radius:14px 14px 14px 4px;padding:11px 13px;font-size:14.5px;margin:0 0 10px;max-width:92%}
.chat-body form{margin-top:14px}
.chat-body textarea{min-height:90px}
.chat-done{background:#e7f6ee;color:#0f5132;border-radius:12px;padding:12px 14px;font-size:14.5px}

.toasts{position:fixed;left:50%;top:18px;transform:translateX(-50%);z-index:90;display:grid;gap:8px}
.toast{background:#101828;color:#fff;padding:12px 18px;border-radius:12px;font-size:14.5px;box-shadow:0 12px 30px -12px rgba(0,0,0,.5)}

/* personal site */
.L-personal{--bg:#fffefb}
.L-personal .site-header{position:static;border:0;background:transparent}
.L-personal .site-header .wrap,.L-personal main .wrap,.L-personal .site-footer .wrap{max-width:780px}
.L-personal .site-header .wrap{min-height:110px}
.L-personal .main-nav a{font-size:16px}
.p-avatar{width:54px;height:54px;border-radius:50%;background:var(--brand);color:#fff;display:grid;place-items:center;font:700 19px var(--font-display)}
.p-name{font:700 24px var(--font-display);color:var(--ink);line-height:1.15}
.p-role{font-size:14.5px;color:var(--muted);display:block}
.p-intro{font-size:19px;line-height:1.7}
.p-hello{font-size:clamp(32px,4vw,44px);margin-bottom:18px}
.L-personal main h2{margin-top:44px}
.posts{list-style:none;padding:0;margin:0}
.posts li{padding:20px 0;border-top:1px solid var(--line)}
.posts a{font:600 20px var(--font-display);text-decoration:none;color:var(--ink)}
.posts a:hover{color:var(--brand);text-decoration:underline}
.posts .date{display:block;font-size:13.5px;color:var(--muted);margin-bottom:3px}
.posts p{margin:6px 0 0;color:var(--muted)}
.subscribe{background:var(--surface);border-radius:16px;padding:24px;margin:44px 0}
.subscribe form{display:flex;gap:10px;flex-wrap:wrap}.subscribe input{flex:1;min-width:200px}
.L-personal .site-footer{background:transparent;color:var(--muted);border-top:1px solid var(--line);padding:26px 0 40px}
.L-personal .site-footer a{color:var(--muted)}

@media (max-width:1024px){
  .site-footer .cols{grid-template-columns:1fr 1fr}
  .main-nav a{padding:8px 8px;font-size:15px}
}
@media (max-width:900px){
  .wrap{padding:0 16px}
  .topbar{display:none}
  .main-nav,.hdr-cta{display:none}
  .menu-btn{display:inline-flex}
  .mobile-nav:not([hidden]){display:grid;gap:2px;padding:6px 16px 14px;border-top:1px solid var(--line);background:var(--bg)}
  .mobile-nav a{padding:12px 4px;color:var(--ink);text-decoration:none;font-weight:600;border-bottom:1px solid var(--line)}
  .H-brand .mobile-nav:not([hidden]){background:var(--brand)}.H-dark .mobile-nav:not([hidden]){background:var(--brand-dark)}
  :is(.H-brand,.H-dark) .mobile-nav a{color:#fff;border-color:rgba(255,255,255,.18)}
  .site-header .wrap{min-height:64px;gap:12px}
  .wordmark{font-size:20px}.wm-tag{font-size:10px}
  .hero-grid{grid-template-columns:1fr;padding:40px 16px 48px;gap:26px}
  .L-band .hero-grid{padding:52px 16px 120px}
  .hero-art{max-width:360px;width:100%;margin:0 auto}
  .L-split .hero-art,.L-promo .quick{order:2}
  .lede{font-size:17px}
  .section{padding:52px 0}
  .g2,.g3,.g4,.why,.steps{grid-template-columns:1fr}
  .steps li::after{display:none}
  .stats{grid-template-columns:1fr 1fr;padding:24px 20px}
  .stats b{font-size:26px}
  .cta-band{padding:28px 22px}
  .contact-grid{grid-template-columns:1fr;padding:28px 16px 56px}
  .row2{grid-template-columns:1fr}
  .svc-block{grid-template-columns:1fr}
  .svc-side{text-align:left}
  .help-layout{grid-template-columns:1fr}
  .help-aside{position:static}
  .site-footer .cols{grid-template-columns:1fr;gap:26px}
  .cookie{flex-direction:column;align-items:stretch;left:10px;right:10px;bottom:10px;padding:16px}
  .cookie .acts{justify-content:stretch}.cookie .acts .btn{flex:1}
  .modal{grid-template-columns:1fr}
  .overlay{place-items:start center;padding:14px}
  .modal-art{min-height:0;padding:16px 22px;flex-direction:row;align-items:center;justify-content:flex-start;gap:12px}
  .modal-art .big{font-size:19px}.modal-art .big+div{display:none}
  .modal-body{padding:22px 22px 18px}
  .chat-launch{right:14px;bottom:14px;padding:13px 16px}
  .chat-panel{right:10px;left:10px;width:auto;bottom:76px}
  .page-hero{padding:36px 0 32px}
  .success{margin:32px 16px 56px}
  .success dl{grid-template-columns:1fr;gap:2px}
  .success dt{margin-top:8px}
  .L-personal .site-header .wrap{min-height:84px}
}
"""

JS = r"""
(function () {
  var cfg = window.__site || {};
  var store = {
    get: function (k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { window.localStorage.setItem(k, v); } catch (e) {} }
  };
  function $(s, r) { return (r || document).querySelector(s); }
  function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function fromTemplate(id) {
    var t = document.getElementById(id);
    return t ? t.content.firstElementChild.cloneNode(true) : null;
  }

  // mobile menu
  var menuBtn = $('.menu-btn'), mobileNav = $('#mobile-nav');
  if (menuBtn && mobileNav) {
    menuBtn.addEventListener('click', function () {
      var open = menuBtn.getAttribute('aria-expanded') === 'true';
      menuBtn.setAttribute('aria-expanded', String(!open));
      mobileNav.hidden = open;
    });
  }

  // FAQ accordions start closed
  $$('.faq-q').forEach(function (b) {
    var panel = document.getElementById(b.getAttribute('aria-controls'));
    if (!panel) return;
    var open = b.getAttribute('data-open') === '1';
    b.setAttribute('aria-expanded', String(open));
    panel.hidden = !open;
    b.addEventListener('click', function () {
      var isOpen = b.getAttribute('aria-expanded') === 'true';
      b.setAttribute('aria-expanded', String(!isOpen));
      panel.hidden = isOpen;
    });
  });

  // toasts
  function toast(text) {
    var box = $('#toasts');
    if (!box) return;
    var d = document.createElement('div');
    d.className = 'toast';
    d.setAttribute('role', 'status');
    d.textContent = text;
    box.appendChild(d);
    setTimeout(function () { d.remove(); }, 5000);
  }
  if (location.hash === '#subscribed') {
    store.set('site:newsletter', 'subscribed');
    toast("Thanks for subscribing! We've sent a welcome email.");
    history.replaceState(null, '', location.pathname + location.search);
  }

  // modal (newsletter)
  var modal = null;
  function setInert(on) {
    var app = $('#app');
    if (!app) return;
    if (on) { app.setAttribute('inert', ''); app.setAttribute('aria-hidden', 'true'); }
    else { app.removeAttribute('inert'); app.removeAttribute('aria-hidden'); }
  }
  function closeModal(mark) {
    if (!modal) return;
    if (mark) store.set('site:newsletter', mark);
    modal.remove();
    modal = null;
    setInert(false);
    document.body.style.overflow = '';
  }

  // cookie banner
  if (cfg.popups && !store.get('site:cookies')) {
    var bar = fromTemplate('tpl-cookie');
    if (bar) {
      document.body.appendChild(bar);
      $$('[data-consent]', bar).forEach(function (b) {
        b.addEventListener('click', function () { store.set('site:cookies', b.getAttribute('data-consent')); bar.remove(); });
      });
    }
  }

  // newsletter popup: from the second page view, never over the contact pages
  // (a page re-rendered with the chat panel open is the same visit: a real widget wouldn't have reloaded it)
  var chatAtLoad = !!document.querySelector('#chat-root .chat-panel');
  var views = (parseInt(store.get('site:views') || '0', 10) || 0) + (chatAtLoad ? 0 : 1);
  store.set('site:views', String(views));
  if (cfg.popups && cfg.newsletter && views >= 2 && !chatAtLoad && !store.get('site:newsletter') &&
      !/^\/contact/.test(location.pathname)) {
    modal = fromTemplate('tpl-newsletter');
    if (modal) {
      document.body.appendChild(modal);
      setInert(true);
      document.body.style.overflow = 'hidden';
      $$('[data-dismiss]', modal).forEach(function (b) { b.addEventListener('click', function () { closeModal('dismissed'); }); });
      modal.addEventListener('mousedown', function (e) { if (e.target === modal) closeModal('dismissed'); });
      var f = $('form', modal);
      f.addEventListener('submit', function (e) {
        var input = $('input[name=email]', f), err = $('.field-err', f);
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(input.value.trim())) {
          e.preventDefault();
          err.hidden = false;
          input.setAttribute('aria-invalid', 'true');
          input.parentNode.classList.add('invalid');
        }
      });
    }
  }

  // chat widget
  var launch = $('.chat-launch'), chatRoot = $('#chat-root');
  function chatPanel() { return $('.chat-panel', chatRoot); }
  function bindChat(p) {
    var x = $('.chat-x', p);
    if (x) x.addEventListener('click', closeChat);
  }
  function openChat() {
    if (!chatRoot || chatPanel()) return;
    var p = fromTemplate('tpl-chat');
    if (!p) return;
    chatRoot.appendChild(p);
    bindChat(p);
    if (launch) launch.setAttribute('aria-expanded', 'true');
  }
  function closeChat() {
    var p = chatPanel();
    if (p) p.remove();
    if (launch) launch.setAttribute('aria-expanded', 'false');
  }
  if (launch) {
    if (chatPanel()) { bindChat(chatPanel()); launch.setAttribute('aria-expanded', 'true'); }
    launch.addEventListener('click', function () { chatPanel() ? closeChat() : openChat(); });
  }

  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    if (modal) closeModal('dismissed'); else closeChat();
  });
})();
"""
