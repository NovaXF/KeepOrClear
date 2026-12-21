"""Desktop organizer; paginated thumbnails keep memory bounded."""
import argparse
import json
import threading
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from tk_runtime import tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageOps, ImageTk
from album import unusable_for_training
from album import (
    ANNOTATION_TAGS, annotation_category, annotation_comparison, annotation_label, annotation_tag_text,
    display_category as category_title, inventory, read_manifest, save_manifest, split_tags, tag_comparison,
)
from dataset_tools import is_disputed

ANNOTATION_SESSION = Path(__file__).parent/'private/annotation-session.json'
QUEUES = {'new': '未标注', 'review': '待复核', 'disputed': '有争议'}
ANNOTATION_STATES = {None: '全部状态', **QUEUES, 'confirmed': '已确认', 'error': '读取失败'}
ALL_BATCHES = '全部批次'


def annotation_state(row):
    if row['error']:
        return 'error'
    if is_disputed(row):
        return 'disputed'
    if not row['label']:
        return 'new'
    return 'confirmed' if row['label_review']=='confirmed' else 'review'

class Organizer:
    annotation_state=staticmethod(annotation_state)
    annotation_states=ANNOTATION_STATES

    def __init__(self, root, manifest=None, workspace=None):
        self.root=root;self.rows=[];self.manifest=None;self.selected=set();self.page=0
        self.photos=[];self.visible=[];self.active=None;self.undo=[];self.redo=[];self.model_center=None
        self.manifest_ranges={};self.manifest_stamps={};self.row_sources=[];self.dataset_options={}
        self.initial_manifest=manifest
        self.workspace=workspace
        self.page_size=12
        self.annotation_queue=None
        from ui_layout import build
        build(self)
        if isinstance(manifest, (list, tuple)) and manifest:self.open_manifests(manifest)
        elif manifest:self.open_manifest(manifest)
        else:self.refresh()

    def choose_category(self,value):
        value = annotation_category(value)
        if value != '全部' and value not in ANNOTATION_TAGS:raise ValueError('请选择图片内容类别')
        if not self.confirm_draft():return
        self.category.set(value);self.refresh(reset=True);self.grid_canvas.yview_moveto(0)
        if self.visible:self.show(self.visible[0])
        else:self.clear_inspector()

    def choose_inspection(self,value):
        if value not in ['全部检查',*self.check_vars]:raise ValueError('检查条件无效')
        if not self.confirm_draft():return
        for name,var in self.check_vars.items():var.set(name==value)
        self.inspection.set(value);self.apply_filters()

    def active_checks(self):
        legacy=self.inspection.get()
        if legacy in self.check_vars:return [legacy]
        return [name for name,var in self.check_vars.items() if var.get()]

    def active_states(self):
        legacy=self.state.get()
        if legacy in self.state_vars:return [legacy]
        return [name for name,var in self.state_vars.items() if var.get()]

    def checkbox_changed(self):
        if self.workspace!='annotation':
            self.inspection.set('全部检查')
            self.state.set('全部状态')
        else:
            self.inspection.set('全部检查')
        self.apply_filters()

    def reset_filters(self):
        if not self.confirm_draft():return
        self.dataset.set(ALL_BATCHES)
        self.annotation_queue=None
        self.clear_filters()
        if self.workspace=='annotation':
            self.manual_basis=False
            self.class_source.set('人工类别')
            self.active=None
        self.apply_filters()

    def clear_filters(self):
        for var in [*self.check_vars.values(),*self.state_vars.values()]:var.set(False)
        self.category.set('全部');self.inspection.set('全部检查');self.state.set('全部状态');self.search.set('');self.tag_filter.set('')
        self.start_date.set('');self.end_date.set('');self.capture_only.set(False)

    def browse_annotations(self):
        self.start_annotation_queue(None)

    def remember_annotation_queue(self):
        if self.annotation_queue not in QUEUES or not self.manifest_ranges:return
        source=self.dataset_options.get(self.dataset.get())
        state={'queue':self.annotation_queue, 'manifests':list(map(str,self.manifest_ranges)),
               'batch':str(source) if source else ''}
        temp=ANNOTATION_SESSION.with_suffix('.tmp')
        try:
            temp.parent.mkdir(parents=True,exist_ok=True)
            temp.write_text(json.dumps(state,ensure_ascii=False),encoding='utf-8')
            temp.replace(ANNOTATION_SESSION)
        except OSError:
            self.summary.config(text='标注已保存，无法记住这次的队列位置。')

    def resume_annotation_queue(self):
        try:
            state=json.loads(ANNOTATION_SESSION.read_text(encoding='utf-8'))
            paths=[Path(path) for path in state['manifests']]
            if state['queue'] not in QUEUES or not paths or not all(path.is_file() for path in paths):
                raise ValueError
        except (OSError,ValueError,TypeError,KeyError):
            source=self.dataset_options.get(self.dataset.get())
            rows=self.rows if source is None else self.rows[self.manifest_ranges[source]]
            states={annotation_state(row) for row in rows}
            self.start_annotation_queue(next((queue for queue in QUEUES if queue in states),'new'))
            return
        if paths!=list(self.manifest_ranges) and not self.guarded(lambda:self.open_manifests(paths)):
            return
        source=Path(state['batch']) if state['batch'] else None
        self.dataset.set(next((name for name,path in self.dataset_options.items() if path==source),ALL_BATCHES))
        self.start_annotation_queue(state['queue'])

    def start_annotation_queue(self,queue):
        if not self.confirm_draft():return
        if not self.manifest_ranges and queue=='new':
            self.import_folder()
            return
        self.annotation_queue=queue
        # Only unlabelled pictures need a default prediction-based category.
        if queue=='new' and not self.manual_basis:
            self.class_source.set('模型预测')
        elif queue!='new' and not self.manual_basis and self.category.get()=='全部':
            self.class_source.set('人工类别')
        self.active=None
        self.apply_filters()
        self.remember_annotation_queue()

    def change_basis(self):
        self.manual_basis=True
        self.apply_filters()

    def change_sort(self):
        if not self.confirm_draft():
            self.sort_order.set(self.applied_order)
            return
        self.applied_order=self.sort_order.get()
        self.active=None
        self.apply_filters()

    def recent_annotations(self):
        if not self.confirm_draft():return
        self.active=None
        self.applied_order='最后操作时间'
        self.sort_order.set(self.applied_order)
        self.reset_filters()
        if not any(row.get('annotated_at') for row in self.rows):
            self.summary.config(text='还没有操作时间记录。下次保存或确认后，这里会把最近改过的图片排在最前。')

    def annotation_batch_changed(self):
        self.apply_filters()
        self.remember_annotation_queue()

    def change_mode(self,value):
        if not self.confirm_draft():return
        self.mode.set(value)
        self.class_source.set('模型预测' if value=='整理相册' and any(r['prediction'] for r in self.rows) else '人工类别')
        self.refresh()
        self.root.update_idletasks()
        if self.active is not None:self.preview(self.rows[self.active]['path'])

    def clear_inspector(self):
        done=self.annotation_queue in QUEUES and not self.batch_counts[self.annotation_queue]
        self.active=None;self.canvas.delete('all');self.info.config(text='这组已标完' if done else '没有符合条件的照片')
        self.label.set('');self.tags.set('')
        hint='可在左侧切换标注状态或更换批次' if done else '试试其他类别或筛选条件'
        self.inspector_caption.config(text=hint);self.model_label.config(text='')
        self.reason_label.config(text='');self.review_badge.config(text='')
        self.reference_label.config(text='—');self.comparison_badge.config(text='');self.prediction_score.config(text='')
        self.prediction_version.config(text='')
        if self.workspace=='annotation':
            self.review_next_button.config(state='disabled')
            self.dispute_next_button.config(state='disabled')

    def apply_filters(self):
        if self.workspace=='client':
            try:
                start = date.fromisoformat(self.start_date.get().strip()) if self.start_date.get().strip() else None
                end = date.fromisoformat(self.end_date.get().strip()) if self.end_date.get().strip() else None
                if start and end and start > end:
                    raise ValueError
            except ValueError:
                self.summary.config(text='请输入有效的 YYYY-MM-DD 日期，开始日期须早于或等于结束日期。')
                return
            self.date_range = (start.isoformat() if start else '', end.isoformat() if end else '')
        if not self.confirm_draft():return
        self.refresh(reset=True);self.grid_canvas.yview_moveto(0)
        if self.workspace=='annotation' and self.active not in self.card_widgets:
            self.active=None
        if self.active not in self.visible:
            if self.visible:self.show(self.visible[0])
            else:self.clear_inspector()

    def toggle_details(self):
        if self.technical_panel.winfo_manager():
            self.technical_panel.pack_forget();self.technical_toggle.configure(text='更多信息  ▾')
        else:
            self.technical_panel.pack(fill='x');self.technical_toggle.configure(text='收起更多信息  ▴')

    def keyboard_navigate(self,delta):
        focus=self.root.focus_get()
        if focus and focus.winfo_class() in {'TEntry','Entry','TCombobox','Text'}:return
        self.navigate(delta)

    def navigate(self,delta):
        if not self.visible:return
        position=self.visible.index(self.active) if self.active in self.visible else -1
        position=max(0,min(len(self.visible)-1,position+delta))
        target=self.visible[position]
        if not self.confirm_draft():return
        if self.page!=position//self.page_size:self.page=position//self.page_size;self.refresh();self.grid_canvas.yview_moveto(0)
        self.show(target)

    def set_current_status(self,value):
        if self.active is None:return
        if not self.confirm_draft():return
        self.status.set(value)
        self.guarded(lambda:self.commit([(self.active,{'status':value})]))

    def review_next(self, dispute=False):
        if self.active is None:return
        if self.workspace=='annotation' and not dispute and not self.label.get():
            messagebox.showinfo('先选主分类','选一个主分类，或点「标为争议并下一张」。',parent=self.root)
            return
        old_visible=list(self.visible);position=old_visible.index(self.active) if self.active in old_visible else -1
        values=self.draft();row=self.rows[self.active]
        if self.workspace=='annotation':
            values['disputed']='是' if dispute else ''
        if values['label']!=row['label']:
            values['label_source']='human_corrected_ai' if row.get('label_source','').startswith('ai') else 'human'
        values['label_review']='confirmed' if values['label'] and not values['disputed'] else 'pending'
        if not self.guarded(lambda:self.commit([(self.active,values)])):return
        if self.workspace=='annotation':
            self.disputed.set(dispute)
        row=self.rows[self.active]
        if self.workspace=='annotation':self.root.focus_set()
        remaining=set(self.visible)
        candidates=[i for i in old_visible[position+1:] if i in remaining]
        if not candidates and self.active not in self.visible:candidates=list(self.visible)
        if candidates:
            target=candidates[0];new_page=self.visible.index(target)//self.page_size
            if new_page!=self.page:self.page=new_page;self.refresh();self.grid_canvas.yview_moveto(0)
            self.show(target)
        elif self.active not in self.visible:
            self.clear_inspector()
        else:
            from ui_layout import inspector
            inspector(self,row)
        self.remember_annotation_queue()

    def guarded(self, action):
        try:return action()
        except Exception as exc:messagebox.showerror('操作未完成',str(exc),parent=self.root)

    def close(self):
        if self.workspace=='client' and getattr(self, 'phone_gallery', None) and self.phone_gallery.busy:
            messagebox.showinfo('手机相册正在工作','请等当前读取或下载结束再退出。',parent=self.root);return
        if any(c.busy for c in getattr(self,'centers',{}).values()) or (self.model_center and self.model_center.busy):
            messagebox.showinfo('任务进行中','请先在训练页停止任务或等待完成。',parent=self.root);return
        if self.active is not None and self.draft()!=self.saved_draft():
            answer=messagebox.askyesnocancel('未保存标注','保存当前图片标注后退出？',parent=self.root)
            if answer is None:return
            if answer and not self.save_active():return
        self.root.destroy()

    def draft(self):
        label = annotation_label(self.label.get(), self.rows[self.active]['label'])
        return dict(label=label,status=self.status.get(),group=self.group.get(),tags=annotation_tag_text(self.tags.get()),disputed='是' if self.disputed.get() else '')

    def saved_draft(self):
        values = {key: self.rows[self.active][key] for key in self.draft()}
        values['tags'] = annotation_tag_text(values['tags'])
        return values

    def switch_section(self, key, prepare=False):
        from ui_layout import BG, WHITE, INK, ACCENT
        from model_center import ModelCenter
        if self.section=='标注' and key!='标注' and not self.confirm_draft():
            return
        if key!='标注':
            source=self.dataset_options.get(self.dataset.get())
            if source is None:
                source=self.row_sources[self.active] if self.active is not None else self.manifest
            context=(source,tuple(self.dataset_options.items()))
            center=self.centers.get(key)
            if center and center.context!=context and not center.busy:
                center.close()
                center=None
            if not center:
                def use_result(result):
                    self.switch_section('标注')
                    if source not in self.manifest_ranges or not self.confirm_draft():
                        messagebox.showinfo('预测清单已保存',str(result),parent=self.root)
                        return
                    paths=[result if path==source else path for path in self.manifest_ranges]
                    self.guarded(lambda:self.open_manifests(paths))
                center=ModelCenter(self.root,source,use_result,team=key=='团队',
                                   batches=self.dataset_options,back=lambda:self.switch_section('标注'))
                center.open_batch=self.open_shared_batch
                center.context=context
                self.centers[key]=center
        self.root.focus_set()
        for other,item in self.sections.items():
            item.config(bg=ACCENT if other==key else BG,fg=WHITE if other==key else INK)
        for panel in self.centers.values():
            panel.host.pack_forget()
        self.section=key
        if key=='标注':
            self.import_tools.pack(side='right')
            self.content.pack(fill='both',expand=True,padx=20,pady=(18,10))
            self.summary.pack(fill='x',padx=22,pady=(0,10))
            self.model_center=None
        else:
            self.content.pack_forget()
            self.summary.pack_forget()
            self.import_tools.pack_forget()
            self.model_center=center
            center.host.pack(fill='both',expand=True)
            if key=='团队':
                center.show('准备数据' if prepare else center.active_page or '权重与实验')

    def models(self, team=False):
        if self.workspace=='annotation':
            return self.switch_section('团队' if team else '实验')
        if not self.manifest:
            messagebox.showinfo('先导入图片','请先导入图片目录或打开清单。',parent=self.root);return
        if not self.confirm_draft():return
        if self.model_center and self.model_center.window.winfo_exists():
            if self.model_center.busy:
                self.model_center.window.lift();return
            self.model_center.close()
        from model_center import ModelCenter
        source = self.dataset_options.get(self.dataset.get())
        if source is None:
            source = self.row_sources[self.active] if self.active is not None else self.manifest
        def use_result(result):
            if source in self.manifest_ranges:
                paths = [result if path==source else path for path in self.manifest_ranges]
                self.guarded(lambda:self.open_manifests(paths))
            else:
                self.guarded(lambda:self.open_manifest(result))
        self.model_center=ModelCenter(self.root,source,use_result,team=team,
                                      batches=self.dataset_options if team else None)

    def confirm_draft(self):
        if self.active is None or self.draft()==self.saved_draft():return True
        answer=messagebox.askyesnocancel('未保存标注','保存当前图片标注？',parent=self.root)
        if answer is None:return False
        return self.save_active() if answer else True

    def open_dialog(self, append=False):
        if self.workspace=='annotation':
            paths=filedialog.askopenfilenames(parent=self.root,title='打开训练集的 manifest.csv',filetypes=[('CSV清单','*.csv')])
            if paths:
                self.guarded(lambda:self.open_manifests([*self.manifest_ranges, *paths] if append else paths))
        else:
            path=filedialog.askopenfilename(filetypes=[('CSV清单','*.csv')])
            if path:self.guarded(lambda:self.open_manifest(path))

    def open_manifest(self,path):
        return self.open_manifests([path])

    @staticmethod
    def manifest_stamp(path):
        stat = path.stat()
        return stat.st_mtime_ns, stat.st_size

    def open_manifests(self, paths):
        if not self.confirm_draft():return
        ranges, stamps, options = {}, {}, {}
        rows, sources = [], []
        for path in dict.fromkeys(Path(item).resolve() for item in paths):
            stamp = self.manifest_stamp(path)
            batch = read_manifest(path)
            if self.manifest_stamp(path) != stamp:
                raise ValueError(f'正在读取时清单发生变化，请重新打开：{path}')
            ranges[path] = slice(len(rows), len(rows)+len(batch))
            stamps[path] = stamp
            rows.extend(batch)
            sources.extend([path]*len(batch))
            name = path.parent.name if path.stem=='manifest' else f'{path.parent.name} / {path.stem}'
            if path.parent.parent.name=='annotation-batches' and (path.parent/'batch.json').is_file():
                name='共享 · '+json.loads((path.parent/'batch.json').read_text(encoding='utf8'))['name']
            label, index = name, 2
            while label==ALL_BATCHES or label in options:
                label = f'{name} ({index})'
                index += 1
            options[label] = path
        if not ranges:return
        self.annotation_queue=None
        self.tag_filter.set('')
        self.dataset.set(ALL_BATCHES)
        self.dataset_picker.configure(values=[ALL_BATCHES, *options])
        self.start_date.set('');self.end_date.set('');self.capture_only.set(False);self.date_range=('', '')
        self.manifest=next(iter(ranges));self.manifest_ranges=ranges;self.manifest_stamps=stamps
        self.rows=rows;self.row_sources=sources;self.dataset_options=options
        self.selected.clear(); self.undo.clear(); self.redo.clear(); self.active=None; self.page=0; self.refresh()
        self.root.update_idletasks()
        if self.visible:self.show(self.visible[0])
        else:self.clear_inspector()
        return True

    def open_shared_batch(self,source):
        source=Path(source).resolve()
        if not self.guarded(lambda:self.open_manifests([*self.manifest_ranges,source])):return
        self.switch_section('标注')
        self.dataset.set(next(k for k,v in self.dataset_options.items() if v==source))
        self.clear_filters()
        self.manual_basis=False
        self.start_annotation_queue(None)

    def import_folder(self):
        folder=filedialog.askdirectory(title='选择要读取的照片目录')
        if not folder:return
        out=filedialog.asksaveasfilename(title='保存私人清单',defaultextension='.csv')
        if not out:return
        self.summary.config(text='正在建立清单…')
        def task():
            try:inventory(folder,out)
            except Exception as exc:self.root.after(0,lambda msg=str(exc):messagebox.showerror('导入失败',msg));return
            self.root.after(0,lambda:self.finish_import(out))
        threading.Thread(target=task,daemon=True).start()

    def finish_import(self,path):
        if self.workspace!='annotation':
            self.guarded(lambda:self.open_manifest(path))
            return
        source=Path(path).resolve()
        if self.guarded(lambda:self.open_manifests([*self.manifest_ranges,source])):
            batch=next(name for name,manifest in self.dataset_options.items() if manifest==source)
            self.dataset.set(batch)
            self.clear_filters()
            self.manual_basis=False
            self.start_annotation_queue('new')

    def refresh(self,reset=False):
        from dataset_tools import is_disputed
        if reset:self.page=0
        counts=Counter(r['sha256'] for r in self.rows if r['sha256'])
        checks=self.active_checks();states=self.active_states()
        category = self.category.get()
        category_field = 'prediction' if self.class_source.get() == '模型预测' else 'label'
        query = self.search.get().strip().casefold()
        tag = self.tag_filter.get()
        dataset = self.dataset_options.get(self.dataset.get())
        start, end = self.date_range
        capture_only = self.workspace=='client' and self.capture_only.get()
        self.visible=[]
        self.category_scope=[]
        self.batch_counts=Counter()
        for i,r in enumerate(self.rows):
            if dataset is not None and dataset!=self.row_sources[i]:continue
            if self.workspace=='annotation':
                status=annotation_state(r)
                self.batch_counts[status]+=1
                if self.annotation_queue and status!=self.annotation_queue:continue
            if '尚未标注' in checks and r['label']:continue
            if '优先复核' in checks:
                try:low=float(r['score'] or 0)<.65
                except ValueError:low=True
                if r['label_review']=='confirmed' or not (low or is_disputed(r) or
                    annotation_category(r['label'])!=annotation_category(r['prediction'])):continue
            if '待复核' in checks and not (r.get('label_source','').startswith('ai') and r.get('label_review')!='confirmed'):continue
            if '完全重复' in checks and (not r['sha256'] or counts[r['sha256']]<2):continue
            if '有争议' in checks and not is_disputed(r):continue
            if '读取失败' in checks and not r['error']:continue
            if '标注与预测不同' in checks and annotation_comparison(r['label'], r['prediction'], r.get('prediction_model','')) != 'different':continue
            if '标签不一致' in checks:
                comparison = tag_comparison(r)
                if comparison is None or not any(comparison[1:3]):continue
            if states and r['status'] not in states:continue
            if tag=='疑似打卡组':
                if not r.get('checkin_group'):continue
            elif tag=='连续字幕组':
                if not r.get('clip_sequence'):continue
            elif tag and tag not in split_tags(r['tags']):continue
            if capture_only and r['date_source'] not in {'EXIF 拍摄时间', '手机拍摄时间'}:continue
            if start or end:
                day = (r['taken_at'] or r['modified_at'])[:10]
                if not day or (start and day < start) or (end and day > end):continue
            if query not in Path(r['path']).name.casefold() and query not in annotation_tag_text(r['tags']).casefold():continue
            if self.workspace=='annotation':self.category_scope.append(r)
            if category in ANNOTATION_TAGS and annotation_category(r[category_field]) != category:continue
            self.visible.append(i)
        order=self.applied_order if self.workspace=='annotation' else '默认'
        if tag=='疑似打卡组':
            self.visible.sort(key=lambda i:(self.rows[i]['checkin_group'],self.rows[i]['taken_at']))
        elif tag=='连续字幕组' or (tag=='语录' and order=='默认'):
            self.visible.sort(key=lambda i:self.rows[i].get('clip_sequence') or '￿')
        elif order=='最后操作时间':
            self.visible.sort(key=lambda i:self.rows[i].get('annotated_at',''),reverse=True)
        elif order in ('照片从新到旧','照片从旧到新'):
            def photo_date(i):
                row=self.rows[i]
                return row['taken_at'] or row['modified_at']
            newest=order=='照片从新到旧'
            self.visible.sort(key=lambda i:(bool(photo_date(i))==newest,photo_date(i)),reverse=newest)
        elif order=='文件名':
            self.visible.sort(key=lambda i:Path(self.rows[i]['path']).name.casefold())
        elif order=='预测分从低到高':
            def score(i):
                try:return float(self.rows[i]['score'])
                except (ValueError,TypeError):return float('inf')
            self.visible.sort(key=score)
        elif '完全重复' in checks:self.visible.sort(key=lambda i:self.rows[i]['sha256'])
        elif self.workspace=='client':
            self.visible.sort(key=lambda i:self.rows[i]['taken_at'] or self.rows[i]['modified_at'], reverse=True)
        from ui_layout import render
        render(self)
        pending=sum(int(r['bytes'] or 0) for r in self.rows if r['status']=='待清理')
        visible_bytes=sum(int(self.rows[i]['bytes'] or 0) for i in self.visible)
        pending_review=sum(r.get('label_source','').startswith('ai') and r.get('label_review')!='confirmed' for r in self.rows)
        if self.workspace=='annotation':
            self.summary.config(text=f"当前批次 {sum(self.batch_counts.values())} 张  ·  已确认 {self.batch_counts['confirmed']} 张  ·  当前显示 {len(self.visible)} 张")
        else:
            self.summary.config(text=f'共 {len(self.rows)} 张 | AI待复核 {pending_review} | 筛选 {len(self.visible)} 张 / {visible_bytes/1024**2:.1f} MB | 已选 {len(self.selected)} | 待处理 {pending/1024**2:.1f} MB（尚未释放）')

    def statistics(self):
        lines=[]
        for label in ['', *ANNOTATION_TAGS]:
            rows=[r for r in self.rows if annotation_category(r['label']) == label]
            lines.append(f"{category_title(label) or '未标注'}：{len(rows)} 张，{sum(int(r['bytes'] or 0) for r in rows)/1024**2:.2f} MB")
        messagebox.showinfo('人工分类统计','\n'.join(lines)+'\n\n按清单逐文件计数，包含重复项；未释放任何空间。',parent=self.root)

    def turn(self,delta):
        self.page=max(0,self.page+delta);self.refresh()
        self.grid_canvas.yview_moveto(0)
    def toggle(self,i,value):
        if value:self.selected.add(i)
        else:self.selected.discard(i)
        self.selection_label.config(text=f'已选 {len(self.selected)} 张')
        if self.selected:self.batch_bar.grid()
        else:self.batch_bar.grid_remove()
    def select_page(self):self.selected.update(self.visible[self.page*self.page_size:(self.page+1)*self.page_size]);self.refresh()
    def clear_selection(self):self.selected.clear();self.refresh()

    def preview(self,path):
        self.render_preview(self.canvas,path)

    def render_preview(self,canvas,path):
        if hasattr(canvas,'_pixel_scroller'):canvas._pixel_scroller.close()
        canvas.delete('all')
        try:
            with Image.open(path) as source:
                if self.workspace=='client' and canvas is self.canvas:
                    from phone_album import original_metadata
                    taken, location, camera = original_metadata(source)
                    metadata = self.technical_info.cget('text')
                    self.technical_info.config(text=f'{metadata}\nEXIF 拍摄时间 {taken or "未记录"}\n位置 {location or "未记录"}\n{camera}')
                im=ImageOps.exif_transpose(source).convert('RGB')
                available_width=max(100,canvas.winfo_width()-8) if canvas.winfo_width()>50 else 320
                available_height=max(120,canvas.winfo_height()-8) if canvas.winfo_height()>50 else 400
                scale=min(1,available_width/im.width,20000/im.height)
                if im.height/im.width<2.7:scale=min(scale,available_height/im.height)
                im=im.resize((max(1,round(im.width*scale)),max(1,round(im.height*scale))))
            canvas.photo=ImageTk.PhotoImage(im);canvas.create_image(max(0,(canvas.winfo_width()-im.width)//2),0,image=canvas.photo,anchor='nw')
            canvas.configure(scrollregion=canvas.bbox('all'));canvas.yview_moveto(0)
        except Exception as exc:canvas.create_text(10,20,text=str(exc),width=450,anchor='nw')

    def show(self,i):
        if not self.confirm_draft():return
        self.active=i; r=self.rows[i]
        from dataset_tools import is_disputed
        self.label.set(category_title(r['label']));self.status.set(r['status']);self.group.set(r['group']);self.tags.set(annotation_tag_text(r['tags']));self.disputed.set(is_disputed(r))
        from ui_layout import inspector
        inspector(self,r)
        self.root.update_idletasks()
        self.preview(r['path'])
        from ui_layout import ACCENT,LINE
        for number,card in self.card_widgets.items():
            card.configure(highlightbackground=ACCENT if number==i else LINE,highlightthickness=2 if number==i else 1)
        if self.workspace=='annotation':
            from ui_layout import reveal_card
            reveal_card(self,i)

    def replace_rows(self, replacements):
        sources = sorted({self.row_sources[i] for i in replacements})
        for path in sources:
            if self.manifest_stamp(path) != self.manifest_stamps[path]:
                raise RuntimeError(f'清单已被其他窗口修改，请重新打开后再保存：{path}')
        updated = self.rows.copy()
        for index, row in replacements.items():
            updated[index] = row
        written = []
        try:
            for path in sources:
                save_manifest(path, updated[self.manifest_ranges[path]])
                written.append(path)
                self.manifest_stamps[path] = self.manifest_stamp(path)
        except Exception:
            for path in reversed(written):
                if self.manifest_stamp(path) == self.manifest_stamps[path]:
                    save_manifest(path, self.rows[self.manifest_ranges[path]])
                    self.manifest_stamps[path] = self.manifest_stamp(path)
            raise
        self.rows=updated

    def filter_snapshot(self):
        variables=[self.dataset,self.category,self.class_source,self.tag_filter,self.search,
                   self.inspection,*self.check_vars.values()]
        return self.annotation_queue,self.manual_basis,[(var,var.get()) for var in variables]

    def focus_picture(self,index):
        if index not in self.visible:return
        page=self.visible.index(index)//self.page_size
        if self.page!=page:
            self.page=page
            from ui_layout import render
            render(self)
        self.active=None
        self.show(index)

    def commit(self,changes):
        updated={i:dict(self.rows[i], **values) for i,values in changes}
        annotation=self.workspace=='annotation'
        target=self.active if self.active in updated else next(iter(updated),None)
        context=self.filter_snapshot() if annotation else None
        if annotation:
            stamp=datetime.now().isoformat(sep=' ',timespec='microseconds')
            for row in updated.values():
                row['annotated_at']=stamp
        invalidated = {self.row_sources[i] for i,values in changes
                       if unusable_for_training(updated[i]) != unusable_for_training(self.rows[i]) or
                       any(key in values and values[key]!=self.rows[i][key] for key in ('label','group','disputed'))}
        for path in invalidated:
            scope=self.manifest_ranges[path]
            for i in range(scope.start,scope.stop):
                if self.rows[i]['split']:
                    updated[i]=dict(updated.get(i,self.rows[i]),split='')
        previous=[(i,self.rows[i]) for i in sorted(updated)]
        self.replace_rows(updated)
        self.redo.clear()
        self.undo.append((previous,target,context))
        self.undo=self.undo[-20:]
        self.refresh()
        if self.active is not None:
            from ui_layout import inspector
            inspector(self,self.rows[self.active])
        return True

    def save_active(self):
        if self.active is None:return True
        def action():
            values=self.draft();old=self.rows[self.active]
            if values['label']!=old['label']:
                values['label_source']='human_corrected_ai' if old.get('label_source','').startswith('ai') else 'human'
                values['label_review']='confirmed' if values['label'] and not values['disputed'] else 'pending'
            index=self.active
            self.commit([(index,values)])
            if self.workspace=='annotation':
                self.root.focus_set()
                if index in self.visible:
                    self.focus_picture(index)
            return True
        return self.guarded(action)

    def confirm_label(self):
        if self.active is None:return
        if not self.confirm_draft():return
        row=self.rows[self.active]
        from dataset_tools import is_disputed
        if not row['label'] or is_disputed(row):
            messagebox.showinfo('还需处理','请先确定类别并取消争议标记，再人工确认。',parent=self.root);return
        self.guarded(lambda:self.commit([(self.active,{'label_review':'confirmed'})]))
        active=self.active;self.active=None;self.show(active)

    def batch_status(self,status):
        if not self.selected:return
        if not self.confirm_draft():return
        self.guarded(lambda:self.commit([(i,{'status':status}) for i in self.selected]))
        if self.active is not None:self.status.set(self.rows[self.active]['status'])

    def keyboard_history(self,event):
        if self.section!='标注':return
        widget=event.widget
        if widget.winfo_class() in ('Entry','TEntry','Text'):return
        if event.keysym.lower()=='y':
            self.redo_last()
        else:
            self.undo_last()
        return 'break'

    def undo_last(self):
        self.restore_history(redo=False)

    def redo_last(self):
        self.restore_history(redo=True)

    def restore_history(self,redo):
        annotation=self.workspace=='annotation'
        source,destination=(self.redo,self.undo) if redo else (self.undo,self.redo)
        if not source:return
        verb='重做' if redo else '撤销'
        if annotation:
            if self.active is not None and self.draft()!=self.saved_draft():
                if not messagebox.askokcancel('还有未保存的修改',
                        f'放弃当前这张的未保存修改，并{verb}上一次操作？',parent=self.root):
                    return
        elif not self.confirm_draft():return
        previous,target,context=source[-1]
        inverse=[(i,self.rows[i]) for i,_ in previous]
        position=self.visible.index(target) if target in self.visible else 0
        try:self.replace_rows(dict(previous))
        except Exception as exc:
            messagebox.showerror(verb+'失败',str(exc),parent=self.root)
            return
        source.pop()
        if annotation:
            destination.append((inverse,target,context))
        active=self.active
        self.active=None
        self.refresh()
        if not annotation:
            if active is not None:self.show(active)
            return
        if redo:
            # A confirmed picture leaves the pending queue. Continue at its former position.
            if target in self.visible:
                self.focus_picture(target)
            elif self.visible:
                self.focus_picture(self.visible[min(position,len(self.visible)-1)])
            else:
                self.clear_inspector()
            self.root.focus_set()
            self.summary.config(text=f'已重做照片 {target+1:03d} 的操作  ·  {Path(self.rows[target]["path"]).name}  ·  还可重做 {len(self.redo)} 步')
            return
        if target not in self.visible:
            self.annotation_queue,self.manual_basis,values=context
            for var,value in values:var.set(value)
            self.refresh()
            if target not in self.visible:
                self.reset_filters()
            self.remember_annotation_queue()
        self.focus_picture(target)
        self.root.focus_set()
        self.summary.config(text=f'已撤销，已回到照片 {target+1:03d}  ·  {Path(self.rows[target]["path"]).name}  ·  还可撤销 {len(self.undo)} 步')

    def export(self):
        if not self.manifest or not self.confirm_draft():return
        out=filedialog.asksaveasfilename(defaultextension='.csv',initialfile='待处理清单.csv')
        if not out:return
        if Path(out).resolve() in self.manifest_ranges:messagebox.showerror('无法导出','请选择其他文件，避免覆盖工作清单');return
        self.guarded(lambda:save_manifest(out,[r for r in self.rows if r['status']=='待清理']))

    def export_cohort(self):
        if not self.visible:
            return
        path = filedialog.asksaveasfilename(parent=self.root, title='另存当前筛选的图片清单',
                                           defaultextension='.csv', initialfile='照片时间批次.csv')
        if not path:
            return
        if Path(path).exists():
            messagebox.showerror('无法导出', '请选择新的清单文件名。', parent=self.root)
            return
        self.guarded(lambda:save_manifest(path, [dict(self.rows[i], split='') for i in self.visible]))

    def usb_dialog(self):
        if self.workspace=='client':
            from phone_gallery import PhoneGallery
            gallery = getattr(self, 'phone_gallery', None)
            if gallery and gallery.window.winfo_exists():
                gallery.window.lift()
            else:
                self.phone_gallery = PhoneGallery(self.root, lambda path:self.guarded(lambda:self.open_manifest(path)))
            return
        from usb_source import AdbSource,Cache,default_adb
        settings_path=Path(__file__).parent/'private/usb-settings.json'
        try:settings=json.loads(settings_path.read_text(encoding='utf-8'))
        except (OSError,ValueError):settings={}
        window=tk.Toplevel(self.root);window.title('KeepOrClear · USB只读接入');window.geometry('1100x720')
        dialog=ttk.Frame(window,padding=8);dialog.pack(side='left',fill='both',expand=True)
        phone_pane=ttk.Frame(window,padding=8);phone_pane.pack(side='right',fill='both',expand=True)
        ttk.Label(phone_pane,text='手机图片独立预览；不会改动当前本地图片标注').pack(fill='x')
        phone_canvas=tk.Canvas(phone_pane,width=480,background='#e9edf1')
        phone_scroll=ttk.Scrollbar(phone_pane,orient='vertical',command=phone_canvas.yview);phone_scroll.pack(side='right',fill='y')
        phone_canvas.configure(yscrollcommand=phone_scroll.set);phone_canvas.pack(fill='both',expand=True)
        phone_canvas.bind('<MouseWheel>',lambda e:phone_canvas.yview_scroll(-int(e.delta/120),'units'))
        adb=tk.StringVar(value=default_adb());folder=tk.StringVar(value=settings.get('folder','/sdcard/DCIM/Camera'));serial=tk.StringVar()
        for title,var in [('ADB可执行文件路径',adb),('设备序列号（单设备可留空）',serial),('指定手机目录',folder)]:
            ttk.Label(dialog,text=title).pack(anchor='w');ttk.Entry(dialog,textvariable=var).pack(fill='x')
        result=tk.Text(dialog,height=12);result.pack(fill='both',expand=True)
        entries=[];listing=ttk.Combobox(dialog,state='readonly');listing.pack(fill='x')
        def background(action,done):
            def worker():
                try:value=action()
                except Exception as exc:self.root.after(0,lambda msg=str(exc):result.insert('end',msg+'\n'));return
                self.root.after(0,lambda:done(value))
            threading.Thread(target=worker,daemon=True).start()
        def source():return AdbSource(adb.get(),serial.get() or None)
        def devices():
            s=source();background(s.devices,lambda value:result.insert('end',str(value)+'\n'))
        def load():
            s=source();path=folder.get()
            def done(value):
                entries[:]=value;listing['values']=[r['remote_path'] for r in value]
                result.insert('end',f'找到{len(value)}张；只传列表，尚未下载图片\n')
                if value:listing.current(len(value)-1)
                settings_path.parent.mkdir(parents=True,exist_ok=True)
                settings_path.write_text(json.dumps({'folder':path},ensure_ascii=False),encoding='utf-8')
            background(lambda:s.list_images(path),done)
        def fetch():
            if listing.current()<0:return
            r=entries[listing.current()];s=AdbSource(adb.get(),r['device'])
            cache=Cache(Path(__file__).parent/'private/usb-cache')
            def done(value):
                self.render_preview(phone_canvas,value);result.insert('end','已读取单张到512MB限额缓存；手机原图未修改\n')
            background(lambda:cache.fetch(s,r['remote_path']),done)
        def collect():
            if listing.current()<0:return
            r=entries[listing.current()]
            destination=filedialog.askdirectory(parent=window,title='选择试标样本库（仅保存所选单图，不复制全相册）')
            if not destination:return
            s=AdbSource(adb.get(),r['device']);cache=Cache(Path(__file__).parent/'private/usb-cache')
            def task():
                from dataset_tools import collect_sample
                path=cache.fetch(s,r['remote_path'])
                return collect_sample(path,destination,r['device'],r['remote_path'])
            def done(manifest):
                self.guarded(lambda:self.open_manifest(manifest))
                result.insert('end','所选单图已另存为持久试标样本；清单可标注，手机原图未改动。来源记录为私人文件。\n')
            background(task,done)
        for title,command in [('检查设备',devices),('读取指定目录列表',load),('预览所选图片',fetch),('保存所选单图为试标样本',collect)]:ttk.Button(dialog,text=title,command=command).pack(fill='x')

def main():
    p=argparse.ArgumentParser();p.add_argument('manifest',nargs='*');p.add_argument('--demo',action='store_true')
    profile=p.add_mutually_exclusive_group()
    profile.add_argument('--annotation',dest='workspace',action='store_const',const='annotation')
    profile.add_argument('--client',dest='workspace',action='store_const',const='client')
    a=p.parse_args()
    if a.demo:
        from demo import create_demo
        a.manifest=[create_demo()]
    root=tk.Tk();Organizer(root,a.manifest,a.workspace);root.mainloop()

if __name__=='__main__':main()
