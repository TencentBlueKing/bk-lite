'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError, getItsmInlineError, ItsmInputError } from '../../components/error-feedback';

import { ImportDialog } from '../../components/import-dialog';
import { useRouter } from 'next/navigation';
import { ItsmDrawer, usePageLeave } from '../../components/interaction-surfaces';
import { ItsmBackButton } from '@/app/itsm/components/back-button';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';
import { Alert, Button, Input, InputNumber, Select, message } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { FieldRow } from '../../components/field-row';
import { useTranslation } from '@/utils/i18n';
import { FieldEditor, type FieldRowError, type TableField } from './field-editor';
interface TableItem { id:number; name:string; key:string; fields?:TableField[] }
interface RowItem { id:number; data:Record<string,unknown> }
interface TableDraft { id?:number; name:string; key:string; fields:TableField[]; fixedKeys:string[] }

export default function DataTablesWorkspace({ tableId }: { tableId?: number }) {
  const router = useRouter();
  const [baseline,setBaseline]=useState('');

  const {t}=useTranslation();
  const api=useItsmApi();
  const [items,setItems]=useState<TableItem[]>([]);
  const [keyword,setKeyword]=useState('');
  useEffect(()=>{setKeyword(sessionStorage.getItem('itsm:tables:search') || '');},[]);
  const search=(value:string)=>{setKeyword(value);sessionStorage.setItem('itsm:tables:search',value);};
  const [permissions,setPermissions]=useState({can_add:false,can_edit:false});
  const [active,setActive]=useState<TableItem|null>(null);
  const [rows,setRows]=useState<RowItem[]>([]);
  const [fields,setFields]=useState<TableField[]>([]);
  const [canEditRows,setCanEditRows]=useState(false);
  const [rowsLoading,setRowsLoading]=useState(false);
  const [rowsError,setRowsError]=useState('');
  const [draft,setDraft]=useState<TableDraft>();
  const [tableErrors,setTableErrors]=useState<{name?: string; key?: string; rows: FieldRowError[]}>({rows:[]});
  const [rowDraft,setRowDraft]=useState<{id?:number;data:Record<string,unknown>}>();
  const [busy,setBusy]=useState(false);
  const leave=usePageLeave(!!(draft && baseline !== JSON.stringify(draft)) || !!(rowDraft && baseline !== JSON.stringify(rowDraft)));
  const [formError,setFormError]=useState('');
  const [rowFieldErrors,setRowFieldErrors]=useState<Record<string,string>>({});
  const [rowPage, setRowPage] = useState({ current: 1, pageSize: 20, total: 0 });
  const rowsRequest=useRef(0);
  useEffect(()=>()=>{rowsRequest.current++;},[]);
  const notify=(error:unknown)=>showItsmError(error, t('itsm.common.operationFailed'), message.error);
  const load=useCallback(async()=>{
    const data=await api.listDataTables() as {items:TableItem[];can_add:boolean;can_edit:boolean};
    setItems(data.items||[]);setPermissions({can_add:!!data.can_add,can_edit:!!data.can_edit});
  },[api.listDataTables]);
  useEffect(()=>{if(api.ready && !tableId) void load().catch(notify);},[api.ready,load,tableId]);

  const openRows=async(item:TableItem, page = rowPage.current, pageSize = rowPage.pageSize)=>{
    const seq=++rowsRequest.current;setActive(item);setRows([]);setFields([]);setRowsError('');setCanEditRows(false);setRowsLoading(true);
    try{
      const data=await api.listDataRows(item.id, page, pageSize) as {page:number;total:number;items:RowItem[];fields?:TableField[];can_edit:boolean};
      if(seq!==rowsRequest.current)return;
      setRowPage({current:data.page, pageSize, total:data.total});
      setRows(data.items||[]);setFields(data.fields||[]);setCanEditRows(data.can_edit===true);
    }catch(error){if(seq===rowsRequest.current)setRowsError(getItsmInlineError(error, t('itsm.form.tables.loadRowsFailed')) || '');}
    finally{if(seq===rowsRequest.current)setRowsLoading(false);}
  };
  useEffect(()=>{
    if (!api.ready || !tableId) return;
    let live=true;
    void api.getDataTable(tableId).then(value=>{if(live)void openRows(value as TableItem, 1, 20);}).catch(error=>{if(live)setRowsError(getItsmInlineError(error, t('itsm.ticket.loadFailed')) || '');});
    return ()=>{live=false;rowsRequest.current++;};
  },[api.ready,tableId,api.getDataTable,t]);
  const editFields=async(item:TableItem)=>{
    try{const data=await api.getDataTable(item.id) as TableItem;setFormError('');setBaseline(JSON.stringify({...data,fields:data.fields||[],fixedKeys:(data.fields||[]).map(f=>f.key)}));setDraft({...data,fields:data.fields||[],fixedKeys:(data.fields||[]).map(f=>f.key)});}catch(error){notify(error);}
  };
  const saveTable=async()=>{
    if(!draft)return;
    const nameError=draft.name.trim() ? '' : t('itsm.form.tables.nameRequired');
    const keyError=draft.key.trim() ? '' : t('itsm.form.tables.keyRequired');
    const seen=new Set<string>();
    const rows=draft.fields.map(field=>{
      const error: FieldRowError={};
      if(!field.label.trim()) error.label=t('itsm.form.tables.fieldNameRequired');
      const key=field.key.trim();
      if(!(/^[A-Za-z][A-Za-z0-9_]{0,63}$/).test(key)) error.key=t('itsm.form.tables.invalidFieldKey');
      else if(seen.has(key)) error.key=t('itsm.form.tables.duplicateFieldKey');
      else seen.add(key);
      return error;
    });
    setTableErrors({name:nameError,key:keyError,rows});
    setFormError(draft.fields.length ? '' : t('itsm.form.tables.atLeastOneField'));
    if(nameError||keyError||!draft.fields.length||rows.some(row=>row.label||row.key))return;
    setBusy(true);
    try{
      const payload={name:draft.name.trim(),key:draft.key.trim(),fields:draft.fields};
      if(draft.id)await api.saveDataTable(draft.id,payload);else await api.createDataTable(payload);
      setDraft(undefined);await load();message.success(t('itsm.form.tables.tableSaved'));
    }catch(error){showItsmError(error, t('itsm.common.saveFailed'), message.error);}finally{setBusy(false);}
  };
  const saveRow=async()=>{
    if(!active||!rowDraft)return;
    const data={...rowDraft.data};
    const invalid: Record<string,string>={};
    for(const f of fields){
      if(['object','array'].includes(f.type)&&typeof data[f.key]==='string'){
        if(data[f.key]==='')data[f.key]=null;
        else try{data[f.key]=JSON.parse(data[f.key] as string);}catch{invalid[f.key]=t('itsm.form.tables.invalidJson');}
      }
    }
    setRowFieldErrors(invalid);
    if(Object.keys(invalid).length)return;
    setBusy(true);setFormError('');
    try{
      await api.saveDataRow(active.id,data,rowDraft.id);setRowDraft(undefined);await openRows(active);message.success(t('itsm.form.tables.rowSaved'));
    }catch(error){showItsmError(error, t('itsm.form.tables.checkDataFormat'), message.error);}finally{setBusy(false);}
  };
  const download=async(id:number)=>{
    try{const data=await api.exportDataTable(id) as {filename:string;content_base64:string};const bytes=Uint8Array.from(atob(data.content_base64),c=>c.charCodeAt(0));const url=URL.createObjectURL(new Blob([bytes]));const link=document.createElement('a');link.href=url;link.download=data.filename;link.click();URL.revokeObjectURL(url);}catch(error){notify(error);}
  };
  const upload=async(file:File)=>{
    setBusy(true);
    try{
      if(!file.name.toLowerCase().endsWith('.xlsx')||file.size>20*1024*1024)throw new ItsmInputError(t('itsm.form.tables.selectXlsxWithinLimit'));
      const content=await new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result||'').split(',')[1]||'');reader.onerror=()=>reject(reader.error);reader.readAsDataURL(file);});
      const created=await api.importDataTable(content,file.name) as TableItem;await load();router.push(`/itsp/form/tables/${created.id}`);message.success(t('itsm.form.tables.tableImported', undefined, { name: created.name }));return true;
    }catch(error){notify(error);return false;}finally{setBusy(false);}
  };
  const beginRow=(row?:RowItem)=>{
    const data={...(row?.data||{})};for(const f of fields)if(['object','array'].includes(f.type)&&data[f.key]!=null)data[f.key]=JSON.stringify(data[f.key],null,2);
    setFormError('');setRowFieldErrors({});setBaseline(JSON.stringify({id:row?.id,data}));setRowDraft({id:row?.id,data});
  };
  const visibleFields=fields.length?fields:Array.from(new Set(rows.flatMap(r=>Object.keys(r.data)))).map(key=>({key,label:key,type:'string'}));
  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    {!tableId && <><ItsmListToolbar search={{value: keyword, onChange: search, label: t('itsm.form.tables.searchTables'), placeholder: t('itsm.admin.searchName')}} actions={<>
{permissions.can_add&&<><ImportDialog accept=".xlsx" onImport={upload} /><ItsmCreateButton onClick={()=>{const initial={name:'',key:'',fields:[{key:'name',label:t('itsm.form.tables.defaultNameField'),type:'string'}],fixedKeys:[]};setFormError('');setBaseline(JSON.stringify(initial));setDraft(initial);}}>{t('itsm.common.create')}</ItsmCreateButton></>}
</>} />
    <CustomTable fill storageKey="itsm:tables:position" queryKey={keyword} rowKey="id" dataSource={items.filter(i=>`${i.name} ${i.key}`.toLowerCase().includes(keyword.trim().toLowerCase()))} columns={[
      {title:t('itsm.form.tables.name'),dataIndex:'name',key:'name',render:(value:string,item:TableItem)=><ItsmListEntry href={`/itsp/form/tables/${item.id}`}>{value}</ItsmListEntry>},{title:t('itsm.admin.key'),dataIndex:'key',key:'key'},
      { fixed: 'right' as const, width: 220,title:t('itsm.common.action'),key:'actions',render:(_:unknown,item:TableItem)=><ItsmRowActions items={[{key: 'action-0', label: t('itsm.admin.data'), kind: 'data' as const, onClick: ()=>router.push(`/itsp/form/tables/${item.id}`)},
        ...(permissions.can_edit ? [{key: 'action-1', label: t('itsm.form.tables.fieldSettings'), kind: 'configure' as const, onClick: ()=>void editFields(item)}] : []),
        {key: 'action-2', label: t('itsm.admin.export'), kind: 'export' as const, onClick: ()=>void download(item.id), more: true}]} />},
    ]}/>
    </>}
    {tableId && <section aria-label={t('itsm.form.tables.tableData')} className="flex min-h-0 flex-1 flex-col">
      <div className="mb-4 flex items-center gap-3"><ItsmBackButton label={t('itsm.form.tables.backToTables')} onClick={()=>leave(()=>router.push('/itsp/form/tables'))} /><span className="text-base font-semibold">{active?.name || t('itsm.form.tables.dataTable')} · {t('itsm.admin.data')}</span><span className="text-xs text-[var(--color-text-3)]">{active?.key}</span></div>
      {rowsError?<Alert type="error" message={rowsError} action={<Button onClick={()=>{if(active)void openRows(active);else if(tableId)void api.getDataTable(tableId).then(value=>openRows(value as TableItem)).catch(notify);}}>{t('itsm.common.tryAgain')}</Button>}/>:<>
        {canEditRows&&<ItsmListToolbar actions={<ItsmCreateButton onClick={()=>beginRow()}>{t('itsm.form.tables.addData')}</ItsmCreateButton>} />}
        <div className="min-h-0 flex-1"><CustomTable serverPagination={{ ...rowPage, onChange: (page, size) => { if (active) void openRows(active, size === rowPage.pageSize ? page : 1, size); } }} rowKey="id" loading={rowsLoading} dataSource={rows} scroll={{ x: 'max-content' }} columns={[
          ...visibleFields.map((f, index)=>({title:f.label||f.key,key:f.key,...(index===0 && visibleFields.length>=6?{fixed:'left' as const,width:160}:{}),render:(_:unknown,row:RowItem)=>row.data[f.key]==null?'':typeof row.data[f.key]==='boolean'?(row.data[f.key]?t('itsm.common.yes'):t('itsm.common.no')):typeof row.data[f.key]==='object'?JSON.stringify(row.data[f.key]):String(row.data[f.key])})),
          ...(canEditRows?[{ fixed: 'right' as const, width: 160,title:t('itsm.common.action'),key:'actions',render:(_:unknown,row:RowItem)=><ItsmRowActions items={[{key: 'action-3', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: ()=>beginRow(row)},
            {key: 'action-4', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.form.tables.deleteRowConfirm')}, onClick: ()=>{const seq=rowsRequest.current;void api.deleteDataRows(active!.id,[row.id]).then(()=>{if(seq===rowsRequest.current)active && void openRows(active);}).catch(notify);}}]} />}]:[]),
        ]}/></div>
      </>}
    </section>}
    {draft&&<ItsmDrawer formValue={draft} title={draft.id?t('itsm.form.tables.fieldSettings'):t('itsm.form.tables.newTable')} open width={850} onCancel={()=>setDraft(undefined)} onOk={()=>void saveTable()} confirmLoading={busy} destroyOnHidden>
      <div className="flex flex-col gap-6"><FieldRow label={t('itsm.form.tables.name')} required error={tableErrors.name}><Input aria-label={t('itsm.form.tables.tableName')} status={tableErrors.name ? 'error' : undefined} value={draft.name} onChange={e=>{setTableErrors({rows:[]});setDraft({...draft,name:e.target.value});}}/></FieldRow><FieldRow label={t('itsm.admin.key')} required error={tableErrors.key}><Input aria-label={t('itsm.form.tables.tableKey')} status={tableErrors.key ? 'error' : undefined} disabled={!!draft.id} value={draft.key} onChange={e=>{setTableErrors({rows:[]});setDraft({...draft,key:e.target.value});}}/></FieldRow>
      <FieldEditor fields={draft.fields} fixedKeys={draft.fixedKeys} errors={tableErrors.rows} onChange={newFields=>{setTableErrors({rows:[]});setDraft({...draft,fields:newFields});}}/>{formError&&<p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{formError}</p>}</div>
    </ItsmDrawer>}
    {rowDraft&&<ItsmDrawer formValue={rowDraft} title={rowDraft.id?t('itsm.form.tables.editData'):t('itsm.form.tables.addData')} open width={650} onCancel={()=>setRowDraft(undefined)} onOk={()=>void saveRow()} confirmLoading={busy} destroyOnHidden><div className="flex flex-col gap-6">
      {fields.map(f=>{const value=rowDraft.data[f.key];const change=(next:unknown)=>{setRowFieldErrors(current=>{const nextErrors={...current};delete nextErrors[f.key];return nextErrors;});setRowDraft({...rowDraft,data:{...rowDraft.data,[f.key]:next}});};return <FieldRow key={f.key} label={f.label||f.key} error={rowFieldErrors[f.key]}>
        {f.type==='number'?<InputNumber aria-label={f.label||f.key} value={value as number} onChange={change} className="!w-full"/>:f.type==='boolean'?<Select aria-label={f.label||f.key} className="w-full" allowClear value={value==null?undefined:String(value)} options={[{value:'true',label:t('itsm.common.yes')},{value:'false',label:t('itsm.common.no')}]} onChange={v=>change(v==null?null:v==='true')}/>:['object','array'].includes(f.type)?<Input.TextArea aria-label={f.label||f.key} status={rowFieldErrors[f.key]?'error':undefined} value={String(value??'')} rows={4} placeholder={f.type==='object'?t('itsm.form.tables.exampleObjectJson'):t('itsm.form.tables.exampleArrayJson')} onChange={e=>change(e.target.value)}/>:<Input aria-label={f.label||f.key} type={f.type==='date'?'date':f.type==='datetime'?'datetime-local':'text'} value={String(value??'')} onChange={e=>change(e.target.value||null)}/>}
      </FieldRow>;})}</div></ItsmDrawer>}
  </div>;
}
