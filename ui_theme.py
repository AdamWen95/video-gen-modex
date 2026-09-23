"""Visual theme and reusable markup for the Modex creative studio."""

from __future__ import annotations

import gradio as gr


STUDIO_HEADER = """
<header class="studio-hero">
  <div class="studio-topline">
    <div class="studio-brand" aria-label="Modex Studio">
      <span class="brand-symbol" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
      <span>MODEX <strong>STUDIO</strong></span>
    </div>
    <span class="studio-kicker">AI 创作工作台</span>
  </div>
  <div class="studio-hero-content">
    <div>
      <h1>让灵感，开始成像。</h1>
      <p>从一句描述，到一张画面，再到一段故事。</p>
    </div>
    <span class="studio-hero-tag">IMAGE <span aria-hidden="true">/</span> VIDEO</span>
  </div>
</header>
"""


VIDEO_EMPTY_HTML = """
<div class="video-empty" role="img" aria-label="等待生成的视频预览">
  <div class="video-empty-art" aria-hidden="true">
    <span class="video-orbit video-orbit-one"></span>
    <span class="video-orbit video-orbit-two"></span>
    <span class="video-play"><span></span></span>
  </div>
  <div class="video-empty-copy">
    <strong>下一幕，由你想象</strong>
    <span>输入画面描述，开始创造属于你的片段。</span>
  </div>
  <span class="video-empty-index" aria-hidden="true">01 / MOTION</span>
</div>
"""


STUDIO_CSS = """
/* The app is intentionally dark in either Gradio theme mode. */
body:has(.gradio-container) { background: #101115; }
.gradio-container {
  --studio-bg: #101115;
  --studio-card: #18191f;
  --studio-field: #22232b;
  --studio-border: #343440;
  --studio-text: #efedf7;
  --studio-muted: #aaa8ba;
  --studio-violet: #b1a0ff;
  background: var(--studio-bg);
  color: var(--studio-text);
  font-family: Inter, "Segoe UI", "Microsoft YaHei UI", system-ui, sans-serif;
  min-height: 100vh;
  padding: 0 clamp(12px, 2.2vw, 28px) 32px;
}
.gradio-container, .gradio-container * { box-sizing: border-box; }
.gradio-container { width: 100% !important; max-width: 1400px !important; margin: 0 auto; }
.gradio-container .main { padding: 8px 0 !important; }

/* A small masthead gives the controls and media a quiet frame. */
.gradio-container .studio-hero {
  max-width: 1360px;
  margin: 0 auto;
  padding: 18px 3px 21px;
  border-bottom: 1px solid var(--studio-border);
}
.gradio-container .studio-topline,
.gradio-container .studio-hero-content,
.gradio-container .studio-brand { display: flex; align-items: center; }
.gradio-container .studio-topline,
.gradio-container .studio-hero-content { justify-content: space-between; gap: 24px; }
.gradio-container .studio-brand {
  gap: 11px; font-size: 13px; font-weight: 700; letter-spacing: .17em;
  color: var(--studio-text); white-space: nowrap;
}
.gradio-container .studio-brand strong { color: var(--studio-violet); font-weight: 700; }
.gradio-container .brand-symbol {
  position: relative; display: grid; grid-template-columns: repeat(2, 7px);
  gap: 3px; transform: rotate(-18deg);
}
.gradio-container .brand-symbol i {
  width: 7px; height: 7px; border-radius: 2px; background: var(--studio-violet);
}
.gradio-container .brand-symbol i:nth-child(2),
.gradio-container .brand-symbol i:nth-child(3) { opacity: .48; }
.gradio-container .studio-kicker {
  color: var(--studio-muted); font-size: 11px; letter-spacing: .16em;
}
.gradio-container .studio-hero-content { align-items: end; margin-top: 22px; }
.gradio-container .studio-hero h1 {
  margin: 0; color: var(--studio-text); font-size: clamp(28px, 3vw, 36px);
  line-height: 1.25; font-weight: 650; letter-spacing: -.035em;
}
.gradio-container .studio-hero p {
  margin: 12px 0 0; color: var(--studio-muted); font-size: 14px; line-height: 1.65;
}
.gradio-container .studio-hero-tag {
  padding: 9px 13px; border: 1px solid var(--studio-border); border-radius: 999px;
  color: var(--studio-muted); font-size: 10px; font-weight: 700;
  letter-spacing: .14em; white-space: nowrap;
}
.gradio-container .studio-hero-tag span { color: var(--studio-violet); padding: 0 4px; }

/* Navigation and studio cards. */
.gradio-container #creation-tabs { max-width: 1360px; margin: 0 auto; }
.gradio-container #creation-tabs > .tab-wrapper [role="tablist"] {
  display: flex; gap: 7px; border-bottom: 1px solid var(--studio-border);
  padding: 14px 0 0; margin-bottom: 18px;
}
.gradio-container #creation-tabs > .tab-wrapper [role="tablist"] button {
  background: transparent; border: 0; border-bottom: 2px solid transparent;
  border-radius: 0; color: var(--studio-muted); font-weight: 600;
  padding: 11px 18px 13px; transition: color .16s, border-color .16s;
}
.gradio-container #creation-tabs > .tab-wrapper [role="tablist"] button:hover,
.gradio-container #creation-tabs > .tab-wrapper [role="tablist"] button.selected {
  color: var(--studio-text); border-bottom-color: var(--studio-violet);
}
.gradio-container .workspace-row { align-items: stretch; gap: 22px; min-width: 0; }
.gradio-container .studio-card {
  min-width: 0; background: var(--studio-card); border: 1px solid var(--studio-border);
  border-radius: 18px; padding: 22px 24px 24px; gap: 16px;
  box-shadow: 0 15px 50px rgba(0, 0, 0, .11);
}
.gradio-container .preview-card { background: #17181d; }
.gradio-container .section-heading { margin-bottom: 0; }
.gradio-container .section-heading .eyebrow,
.gradio-container .section-heading > span {
  color: var(--studio-violet); display: block; font-size: 10px;
  font-weight: 750; letter-spacing: .16em; text-transform: uppercase;
}
.gradio-container .section-heading h2 {
  margin: 8px 0 0; color: var(--studio-text); font-size: 21px;
  font-weight: 650; letter-spacing: -.02em;
}
.gradio-container .section-heading p {
  color: var(--studio-muted); font-size: 12px; line-height: 1.6; margin: 7px 0 0;
}
.gradio-container .field-group { margin-bottom: 0; background: transparent; }
.gradio-container .field-group .styler { background: transparent; gap: 12px; }
.gradio-container .field-hint { color: var(--studio-muted); font-size: 12px; line-height: 1.55; }
.gradio-container .field-hint p { color: #aaa8ba; font-size: 12px; line-height: 1.65; margin: 0; }
.gradio-container .form-divider {
  display: flex; align-items: center; gap: 13px; margin: 25px 0 18px;
  color: var(--studio-muted); font-size: 11px; font-weight: 650;
  letter-spacing: .11em;
}
.gradio-container .form-divider::after {
  content: ""; flex: 1; height: 1px; background: var(--studio-border);
}
.gradio-container .workflow-note {
  margin-top: 21px; padding: 16px 17px; border: 1px solid #403b55;
  border-radius: 11px; background: linear-gradient(120deg, #252332, #211f29);
}
.gradio-container .workflow-note span {
  color: #c3b5ff; font-size: 11px; font-weight: 700; letter-spacing: .08em;
}
.gradio-container .workflow-note p {
  color: var(--studio-muted); font-size: 12px; line-height: 1.6;
  margin: 7px 0 0;
}
.gradio-container .compact-row { gap: 12px; min-width: 0; }
.gradio-container .compact-row > * { min-width: 0; }

/* Forms keep enough contrast for long creative prompts. */
.gradio-container label, .gradio-container .block-label { color: var(--studio-text); }
.gradio-container input, .gradio-container textarea,
.gradio-container select { color: var(--studio-text); }
.gradio-container input::placeholder, .gradio-container textarea::placeholder {
  color: #858394; opacity: 1;
}
.gradio-container .prompt-field textarea { min-height: 118px; line-height: 1.65; }
.gradio-container :is(input, textarea, select, button, [role="tab"]):focus-visible {
  outline: 2px solid var(--studio-violet); outline-offset: 2px;
}
.gradio-container .studio-card .form {
  border: 0; box-shadow: none; background: transparent; gap: 14px; overflow: visible;
}
.gradio-container .studio-card .block:not(.studio-accordion):not(#image-gallery) {
  border: 0; box-shadow: none; background: transparent; padding: 0;
}
.gradio-container #video-mode { margin-bottom: 0; }
.gradio-container #video-mode .wrap { display: flex; gap: 8px; }
.gradio-container #video-mode label { flex: 1; justify-content: center; padding: 10px 6px; }
.gradio-container #video-mode label.selected { background: #302a47; border-color: #8273b5; }
.gradio-container button:disabled, .gradio-container .secondary:disabled {
  background: #202129; border-color: #30313b; color: #777584; opacity: 1;
}
.gradio-container .compact-row button { min-height: 38px; }
.gradio-container .studio-card label > span,
.gradio-container .studio-card [data-testid="block-info"] { color: #bcbacb; }

.gradio-container #video-mode label { cursor: pointer; }
.gradio-container .create-button { margin-top: 7px; }
.gradio-container button.create-button {
  min-height: 46px; font-size: 14px; font-weight: 700; letter-spacing: .025em;
  box-shadow: 0 7px 20px rgba(177, 160, 255, .13);
}
.gradio-container .studio-accordion {
  margin-top: 0; border-color: var(--studio-border);
  background: #1c1d24; border-radius: 12px;
}
.gradio-container .studio-accordion summary { color: var(--studio-muted); }
.gradio-container .status-field textarea,
.gradio-container .status-field input { font-size: 12px; color: var(--studio-muted); }
.gradio-container .status-field :is(textarea, input):disabled {
  color: #c5c2d1; -webkit-text-fill-color: #c5c2d1; opacity: 1;
}

/* The media pane is deliberately darker so generated work comes forward. */
.gradio-container #image-gallery,
.gradio-container #video-stage { min-width: 0; }
.gradio-container #image-gallery { background: #111217; border-radius: 12px; }
.gradio-container #image-gallery img { object-fit: contain; }
.gradio-container #image-gallery .empty {
  display: flex; flex-direction: column; gap: 20px; color: #8d80b8;
  background: radial-gradient(ellipse at center, #24212e 0%, #111217 72%);
}
.gradio-container #image-gallery .empty .icon { width: 42px; height: 42px; }
.gradio-container #image-gallery .empty::after {
  content: "每一张画面，都从一个想法开始"; color: #aaa8ba; font-size: 13px;
}
.gradio-container .video-empty,
.gradio-container video.video-player {
  position: relative; width: 100%; aspect-ratio: 16 / 9; min-height: 260px;
  overflow: hidden; border-radius: 13px; border: 1px solid #343440;
  background: radial-gradient(ellipse at 52% 38%, #262433 0%, #1b1b25 37%, #101116 75%);
}
.gradio-container .video-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; }
.gradio-container .video-empty::before {
  content: ""; position: absolute; inset: 14px; border: 1px solid rgba(239,237,247,.07);
  border-radius: 7px; pointer-events: none;
}
.gradio-container .video-empty-art {
  position: relative; width: 110px; height: 110px; display: grid; place-items: center;
}
.gradio-container .video-orbit {
  position: absolute; inset: 6px; border: 1px solid rgba(177,160,255,.22);
  border-radius: 32px; transform: rotate(34deg);
}
.gradio-container .video-orbit-two {
  inset: 16px; transform: rotate(-32deg); border-color: rgba(177,160,255,.14);
}
.gradio-container .video-play {
  position: relative; width: 45px; height: 45px; display: grid; place-items: center;
  border-radius: 50%; background: var(--studio-violet);
  box-shadow: 0 0 28px rgba(177,160,255,.3);
}
.gradio-container .video-play span {
  width: 0; height: 0; border-top: 6px solid transparent;
  border-bottom: 6px solid transparent; border-left: 9px solid #22202c;
  margin-left: 3px;
}
.gradio-container .video-empty-copy {
  position: relative; z-index: 1; display: grid; gap: 8px;
  text-align: center; margin-top: 6px; padding: 0 20px;
}
.gradio-container .video-empty-copy strong {
  font-size: 17px; font-weight: 650; letter-spacing: .02em; color: var(--studio-text);
}
.gradio-container .video-empty-copy span { font-size: 12px; color: var(--studio-muted); }
.gradio-container .video-empty-index {
  position: absolute; bottom: 25px; right: 28px; font-size: 10px;
  letter-spacing: .12em; color: #777584;
}
.gradio-container video.video-player { display: block; height: auto; object-fit: contain; }
.gradio-container .studio-footer {
  max-width: 1360px; margin: 28px auto 0; padding: 21px 2px 0;
  display: flex; justify-content: space-between; gap: 20px;
  border-top: 1px solid var(--studio-border); color: #858394;
  font-size: 11px; letter-spacing: .02em;
}

/* Gradio scopes selectors inside media queries to the app content. */
@media (max-width: 900px) {
  .workspace-row { flex-direction: column; gap: 16px; }
  .workspace-row > .studio-card { width: 100%; max-width: none; }
  .studio-hero { padding-bottom: 25px; }
}
@media (max-width: 600px) {
  .studio-hero { padding: 20px 2px 22px; }
  .studio-hero-content { margin-top: 29px; align-items: start; }
  .studio-hero h1 { font-size: 30px; }
  .studio-hero p { font-size: 12px; }
  .studio-hero-tag { display: none; }
  .studio-kicker { font-size: 10px; }
  .studio-card { padding: 19px 17px 21px; border-radius: 14px; }
  #creation-tabs > .tab-wrapper [role="tablist"] { margin-bottom: 17px; }
  #creation-tabs > .tab-wrapper [role="tablist"] button { padding: 10px 14px 12px; }
  .compact-row { flex-wrap: wrap; }
  .video-empty, video.video-player { min-height: 220px; }
  .studio-footer { flex-wrap: wrap; }
  #video-mode label { font-size: 12px; gap: 5px; white-space: nowrap; }
}
@media (prefers-reduced-motion: reduce) {
  #creation-tabs > .tab-wrapper [role="tablist"] button { transition: none; }
}
"""


def studio_theme() -> gr.themes.Base:
    """Return a Gradio 6 theme with the same dark palette in both modes."""

    return gr.themes.Base(
        font=("Segoe UI", "Microsoft YaHei UI", "PingFang SC", "system-ui", "sans-serif"),
        font_mono=("Consolas", "ui-monospace", "monospace"),
    ).set(
        body_background_fill="#101115",
        body_background_fill_dark="#101115",
        body_text_color="#efedf7",
        body_text_color_dark="#efedf7",
        body_text_color_subdued="#aaa8ba",
        body_text_color_subdued_dark="#aaa8ba",
        background_fill_primary="#18191f",
        background_fill_primary_dark="#18191f",
        background_fill_secondary="#22232b",
        background_fill_secondary_dark="#22232b",
        block_background_fill="#18191f",
        block_background_fill_dark="#18191f",
        panel_background_fill="#18191f",
        panel_background_fill_dark="#18191f",
        input_background_fill="#22232b",
        input_background_fill_dark="#22232b",
        input_background_fill_focus="#292a35",
        input_background_fill_focus_dark="#292a35",
        border_color_primary="#343440",
        border_color_primary_dark="#343440",
        block_border_color="#343440",
        block_border_color_dark="#343440",
        panel_border_color="#343440",
        panel_border_color_dark="#343440",
        input_border_color="#41414f",
        input_border_color_dark="#41414f",
        input_border_color_focus="#b1a0ff",
        input_border_color_focus_dark="#b1a0ff",
        color_accent="#b1a0ff",
        color_accent_soft="#2c293d",
        color_accent_soft_dark="#2c293d",
        block_label_text_color="#efedf7",
        block_label_text_color_dark="#efedf7",
        block_info_text_color="#aaa8ba",
        block_info_text_color_dark="#aaa8ba",
        button_primary_background_fill="#b1a0ff",
        button_primary_background_fill_dark="#b1a0ff",
        button_primary_background_fill_hover="#c2b5ff",
        button_primary_background_fill_hover_dark="#c2b5ff",
        button_primary_border_color="#b1a0ff",
        button_primary_border_color_dark="#b1a0ff",
        button_primary_text_color="#191723",
        button_primary_text_color_dark="#191723",
        button_primary_text_color_hover="#191723",
        button_primary_text_color_hover_dark="#191723",
        button_secondary_background_fill="#252631",
        button_secondary_background_fill_dark="#252631",
        button_secondary_text_color="#efedf7",
        button_secondary_text_color_dark="#efedf7",
        button_secondary_border_color="#41414f",
        button_secondary_border_color_dark="#41414f",
        link_text_color="#c2b5ff",
        link_text_color_dark="#c2b5ff",
        link_text_color_hover="#d2c9ff",
        link_text_color_hover_dark="#d2c9ff",
        input_placeholder_color="#858394",
        input_placeholder_color_dark="#858394",
        block_radius="12px",
        input_radius="9px",
        button_large_radius="10px",
        button_medium_radius="9px",
        button_small_radius="8px",
    )
