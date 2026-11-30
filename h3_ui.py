"""MiniMax-H3 workspace: local uploads, persisted recovery, authenticated playback."""
import time
import gradio as gr
from h3_api import H3Client, H3Error
from h3_config import configuration_notice
from h3_jobs import H3Jobs, MODES, TERMINAL, describe
from h3_profiles import PRESETS,profile_choices,profile_notice

H3_CSS = """
#h3-reference-video .file-preview, #h3-reference-video .file-preview td {
  background: #22232b !important; color: #efedf7 !important;
}
#h3-reference-video .filename, #h3-reference-video .filename * {
  color: #efedf7 !important;
}
"""

def polling_active(record):
    return bool(record and record.get('job_id') and record['status'] in {'queued','submitting','running','cancel_requested'} and not record.get('last_query_error') and time.time()-record.get('created_at',time.time())<10800)

def safe_details(record):
    return {key:record.get(key) for key in ['receipt_id','job_id','mode','preset','duration_seconds','status','created_at','updated_at','submit_attempts','error','download_error']}

def choices(service):
    return [(time.strftime('%m-%d %H:%M',time.localtime(r['created_at']))+' · '+MODES.get(r['mode'],r['mode'])+' · '+r['status']+' · '+r['receipt_id'][-6:],r['receipt_id']) for r in service.recent()[:50]]

def build_h3_tab(demo):
    with gr.Tab('MiniMax-H3',id='h3'):
        current=gr.State('');timer=gr.Timer(3,active=False)
        with gr.Row(elem_classes=['workspace-row']):
            with gr.Column(scale=5,min_width=320,elem_classes=['studio-card','composer-card']):
                gr.HTML('<div class="section-heading"><span class="eyebrow">MINIMAX-H3</span><h2>让参考画面动起来</h2><p>选择文字、图片、视频，或将两种参考结合。</p></div>')
                connection=gr.Markdown(configuration_notice(),elem_id='h3-connection')
                mode=gr.Radio([(label,key) for key,label in MODES.items()],value='t2v',label='H3 生成方式',elem_id='h3-mode')
                prompt=gr.Textbox(label='H3 画面描述',lines=5,placeholder='描述主体、动作和镜头；混合参考可使用 <Picture 1> 与 <Video 1>。',elem_id='h3-prompt')
                with gr.Group(visible=False) as image_group:
                    image=gr.Image(label='H3 参考图片',sources=['upload'],type='filepath',height=200,elem_id='h3-image')
                    gr.Markdown('PNG / JPEG / WebP，最多20 MiB。图片直接传到你的 H3 服务。',elem_classes=['field-hint'])
                with gr.Group(visible=False) as video_group:
                    video=gr.File(label='H3 参考视频',file_types=['.mp4'],type='filepath',elem_id='h3-reference-video')
                    gr.Markdown('MP4，2–15秒，最多100 MiB。超过5秒时，请明确选取片段。',elem_classes=['field-hint'])
                    segment=gr.Checkbox(label='使用指定参考片段',value=False,elem_id='h3-segment')
                    with gr.Row(visible=False) as segment_fields:
                        start=gr.Number(label='片段起点 / 秒',value=0,minimum=0)
                        duration=gr.Number(label='片段时长 / 秒',value=5,minimum=2,maximum=5)
                preset=gr.Radio(PRESETS,value='preview_480p',label='H3 分辨率',elem_id='h3-preset')
                output_seconds=gr.Dropdown([5],value=5,label='H3 输出时长 / 秒',elem_id='h3-duration')
                specification=gr.Markdown(profile_notice('preview_480p',5),elem_id='h3-specification')
                seed=gr.Number(label='H3 随机种子',value=42,precision=0,minimum=0,maximum=4294967295)
                submit=gr.Button('开始生成 H3 视频',variant='primary',elem_id='h3-submit',elem_classes=['create-button'])
                with gr.Accordion('找回 H3 任务',open=False):
                    history=gr.Dropdown(choices=[],value=None,label='本机任务记录',elem_id='h3-history')
                    list_button=gr.Button('刷新任务列表')
                    load_button=gr.Button('打开选中任务')
                    remote_id=gr.Textbox(label='H3 服务端任务编号',placeholder='job_…',elem_id='h3-remote-id')
                    import_button=gr.Button('按任务编号找回')
                    gr.Markdown('刷新页面后可从本机记录继续查询。找回和下载不会创建新任务。')
            with gr.Column(scale=6,min_width=320,elem_classes=['studio-card','preview-card']):
                gr.HTML('<div class="section-heading"><span class="eyebrow">H3 / PREVIEW</span><h2>作品预览</h2><p>视频校验后保存在本机，方便预览和下载。</p></div>')
                player=gr.Video(label='H3 生成视频',interactive=False,height=360,elem_id='h3-player')
                status=gr.Textbox(label='H3 任务状态',value=describe(None),lines=3,max_lines=7,interactive=False,elem_id='h3-status')
                job_number=gr.Textbox(label='当前 H3 任务编号',interactive=False,buttons=['copy'],elem_id='h3-job-id')
                with gr.Row():
                    query=gr.Button('查询 / 重试下载',elem_id='h3-query')
                    cancel=gr.Button('取消 H3 任务',interactive=False,elem_id='h3-cancel')
                confirm=gr.Button('确认提交结果（复用原请求）',visible=False,elem_id='h3-confirm')
                download=gr.DownloadButton('下载 H3 视频',interactive=False,elem_id='h3-download')
                with gr.Accordion('连接与任务详情',open=False):
                    check=gr.Button('检查 H3 连接')
                    details=gr.JSON(label='H3 任务详情',value={})
        outputs=[status,player,download,current,job_number,history,timer,cancel,confirm,details]

        def view(record):
            service=H3Jobs();local=record.get('local_video')
            uncertain=record['status'] in {'submitting','submission_unknown'} and not record.get('job_id')
            return (describe(record),local,gr.DownloadButton(value=local,interactive=bool(local)),record['receipt_id'],record.get('job_id') or '',
                    gr.Dropdown(choices=choices(service),value=record['receipt_id']),gr.Timer(active=polling_active(record)),
                    gr.Button(interactive=record['status'] not in TERMINAL),gr.Button(visible=uncertain,interactive=record['submit_attempts']<2),safe_details(record))

        def error(exc):
            # Keep the last displayed result and receipt. Never expose exception internals.
            message=str(exc) if isinstance(exc,(ValueError,H3Error)) else '本地操作未完成，请保留任务记录并查看后台状态。'
            return (message,gr.skip(),gr.skip(),gr.skip(),gr.skip(),gr.skip(),gr.Timer(active=False),gr.skip(),gr.skip(),gr.skip())

        def create(*args):
            yield ('正在校验并提交 H3 素材…',gr.skip(),gr.skip(),gr.skip(),gr.skip(),gr.skip(),gr.Timer(active=False),gr.skip(),gr.skip(),gr.skip())
            try:yield view(H3Jobs().submit(*args))
            except Exception as exc:yield error(exc)

        def refresh(receipt):
            if not receipt:return error(ValueError('请先选择或找回一个 H3 任务。'))
            try:return view(H3Jobs().refresh(receipt))
            except Exception as exc:return error(exc)

        def cancel_task(receipt):
            try:return view(H3Jobs().cancel(receipt))
            except Exception as exc:return error(exc)

        def confirm_task(receipt):
            try:return view(H3Jobs().confirm_submission(receipt))
            except Exception as exc:return error(exc)

        def import_task(job_id):
            try:return view(H3Jobs().import_job(job_id))
            except Exception as exc:return error(exc)

        def restore():
            try:
                records=H3Jobs().recent()
                if records:return view(next((r for r in records if r['status'] not in TERMINAL),records[0]))
                return (describe(None),None,gr.DownloadButton(interactive=False),'','',gr.Dropdown(choices=[],value=None),gr.Timer(active=False),gr.Button(interactive=False),gr.Button(visible=False),{})
            except Exception as exc:return error(exc)

        def refresh_list():
            try:return gr.Dropdown(choices=choices(H3Jobs()))
            except (ValueError,OSError):raise gr.Error('H3 任务列表读取失败，请检查本机记录；原记录未删除。') from None

        def check_connection():
            client=None
            try:
                client=H3Client();cap=client.capabilities()
                if set(cap.get('modes',[]))!=set(MODES):raise H3Error('服务当前未提供完整四种模式。')
                return '连接正常 · HTTPS 证书验证通过 · 四种生成方式可用'
            except (ValueError,H3Error) as exc:return str(exc)
            finally:
                if client:client.close()

        common={'outputs':outputs,'concurrency_limit':1,'concurrency_id':'h3_tasks','trigger_mode':'once','api_name':False}
        submit.click(create,inputs=[mode,prompt,image,video,seed,segment,start,duration,preset,output_seconds],**common)
        timer.tick(refresh,inputs=current,show_progress='hidden',**common)
        query.click(refresh,inputs=current,**common)
        cancel.click(cancel_task,inputs=current,**common)
        confirm.click(confirm_task,inputs=current,**common)
        load_button.click(refresh,inputs=history,**common)
        import_button.click(import_task,inputs=remote_id,**common)
        demo.load(restore,**common)
        list_button.click(refresh_list,outputs=history,queue=False,api_name=False)
        check.click(check_connection,outputs=connection,concurrency_limit=1,concurrency_id='h3_tasks',api_name=False)
        mode.change(lambda m:(gr.Group(visible=m in {'i2v','image_video'}),gr.Group(visible=m in {'v2v','image_video'})),inputs=mode,outputs=[image_group,video_group],queue=False,api_name=False)
        segment.change(lambda enabled:gr.Row(visible=enabled),inputs=segment,outputs=segment_fields,queue=False,api_name=False)
        preset.change(lambda p:(gr.Dropdown(choices=profile_choices(p),value=5),profile_notice(p,5)),inputs=preset,outputs=[output_seconds,specification],queue=False,api_name=False)
        output_seconds.change(profile_notice,inputs=[preset,output_seconds],outputs=specification,queue=False,api_name=False)
