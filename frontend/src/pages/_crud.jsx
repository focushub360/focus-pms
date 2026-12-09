import { useCallback, useEffect, useState } from "react";
import { api, canEditArchive, errMsg, hasPerm } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import ImportDialog from "@/components/ImportDialog";

export function makeCrudPage({
  title,
  subtitle,
  endpoint,
  perm,
  fields,
  rowRender,
  headers,
  defaultForm,
  testid,
  allowAllAccess = false,
  supportsArchive = false,
  extraOptionsLoader,
  renderHeaderExtra,
  renderPageExtra,
}) {
  return function Page() {
    const { user } = useAuth();
    const canCreate = allowAllAccess || hasPerm(user, perm);
    const canModifyRestricted = supportsArchive ? canEditArchive(user) : allowAllAccess || hasPerm(user, perm);
    const [rows, setRows] = useState([]);
    const [users, setUsers] = useState([]);
    const [extraOptions, setExtraOptions] = useState({});
    const [show, setShow] = useState(false);
    const [editingRow, setEditingRow] = useState(null);
    const [showArchived, setShowArchived] = useState(false);
    const [importing, setImporting] = useState(false);
    const entity = ["/leads", "/accounts"].includes(endpoint) ? endpoint.slice(1) : null;
    const [form, setForm] = useState({ ...defaultForm });

    const load = useCallback(async () => {
      try {
        const params = supportsArchive && showArchived && canModifyRestricted ? { include_archived: true } : {};
        const [r, u] = await Promise.all([
          api.get(endpoint, { params }),
          api.get("/users").catch(() => ({ data: [] })),
        ]);
        setRows(r.data || []);
        setUsers(u.data || []);
        if (extraOptionsLoader) {
          const extra = await extraOptionsLoader();
          setExtraOptions(extra || {});
        }
      } catch {}
    }, [showArchived, canModifyRestricted]);

    useEffect(() => { load(); }, [load]);

    const openCreate = () => {
      setEditingRow(null);
      setForm({ ...defaultForm, owner_id: user.id });
      setShow(true);
    };

    const openEdit = (row) => {
      setEditingRow(row);
      const next = { ...defaultForm };
      for (const f of fields) {
        const val = row[f.key];
        next[f.key] = f.type === "date" && val ? String(val).slice(0, 10) : (val ?? defaultForm[f.key] ?? "");
      }
      setForm(next);
      setShow(true);
    };

    const save = async (e) => {
      e.preventDefault();
      try {
        const body = { ...form };
        for (const f of fields) {
          if ((f.type === "date" || f.type === "time") && body[f.key] === "") {
            body[f.key] = null;
          }
        }
        if (editingRow) {
          await api.patch(`${endpoint}/${editingRow.id}`, body);
          toast.success("Updated successfully");
        } else {
          await api.post(endpoint, body);
          toast.success("Saved");
        }
        setShow(false);
        setEditingRow(null);
        load();
      } catch (err) {
        toast.error(errMsg(err));
      }
    };

    const toggleArchive = async (row) => {
      try {
        const act = row.is_archived ? "restore" : "archive";
        await api.post(`${endpoint}/${row.id}/${act}`);
        toast.success(row.is_archived ? "Record restored" : "Record archived");
        load();
      } catch (err) {
        toast.error(errMsg(err));
      }
    };

    const removeRow = async (row) => {
      if (!window.confirm(`Delete "${row.name || row.title || "this record"}"?`)) return;
      try {
        await api.delete(`${endpoint}/${row.id}`);
        toast.success("Deleted");
        load();
      } catch (err) {
        toast.error(errMsg(err));
      }
    };

    return (
      <div className="space-y-6" data-testid={testid}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl lg:text-3xl font-bold" style={{ color: "#262262" }}>{title}</h1>
            <p className="text-sm text-slate-500 mt-1">{subtitle}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            {supportsArchive && canModifyRestricted && (
              <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
                <input
                  type="checkbox"
                  checked={showArchived}
                  onChange={(e) => setShowArchived(e.target.checked)}
                  data-testid={`${testid}-show-archived`}
                />
                Show archived
              </label>
            )}
            {canCreate && entity && <button className="fe-btn-secondary" onClick={() => setImporting(true)} data-testid={`${testid}-import`}>Bulk import</button>}
            {renderHeaderExtra && renderHeaderExtra(user, load)}
            {canCreate && <button className="fe-btn-primary" onClick={openCreate} data-testid={`${testid}-new`}>+ New</button>}
          </div>
        </div>
        {importing && <ImportDialog entity={entity} onClose={() => setImporting(false)} onDone={load} />}
        <div className="bg-white border border-slate-200 rounded-lg overflow-x-auto">
          <table className="fe-table">
            <thead><tr>{headers.map((h, i) => <th key={`${h}-${i}`}>{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((r) => rowRender(r, users, load, { canEdit: canModifyRestricted, openEdit, toggleArchive, removeRow, user }))}
              {rows.length === 0 && <tr><td colSpan={headers.length} className="text-center text-slate-400 py-6">No records yet.</td></tr>}
            </tbody>
          </table>
        </div>
        {renderPageExtra && renderPageExtra({ rows, users, reload: load, user, canEdit: canModifyRestricted })}
        {show && (
          <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 flex items-start justify-center p-4 overflow-y-auto">
            <form onSubmit={save} className="bg-white rounded-xl shadow-xl max-w-2xl w-full my-8 p-6 border border-slate-200">
              <h2 className="text-xl font-bold" style={{ color: "#262262" }}>
                {editingRow ? `Edit ${title.slice(0, -1)}` : `New ${title.slice(0, -1)}`}
              </h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4">
                {fields.filter((f) => !f.showWhen || f.showWhen(form)).map((f) => (
                  <div key={f.key} className={f.full ? "md:col-span-2" : ""}>
                    <label className="fe-kpi-label">{f.label}</label>
                    {f.type === "select" ? (
                      <select value={form[f.key] || ""} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className="fe-input mt-1">
                        {f.options.map((o) => <option key={o.value || o} value={o.value || o}>{o.label || o}</option>)}
                      </select>
                    ) : f.type === "users" ? (
                      <select value={form[f.key] || ""} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className="fe-input mt-1">
                        <option value="">— Select —</option>
                        {users.filter((u) => u.is_sales_contributor && u.is_active).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                      </select>
                    ) : f.type === "datalist" ? (
                      <>
                        <input
                          type="text"
                          list={`dl-${f.key}`}
                          required={f.required}
                          value={form[f.key] ?? ""}
                          onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                          className="fe-input mt-1"
                        />
                        <datalist id={`dl-${f.key}`}>
                          {(extraOptions[f.optionsKey] || []).map((opt) => (
                            <option key={opt} value={opt} />
                          ))}
                        </datalist>
                      </>
                    ) : (
                      <input type={f.type || "text"} required={f.required} value={form[f.key] ?? ""} onChange={(e) => setForm({ ...form, [f.key]: f.type === "number" ? Number(e.target.value) : e.target.value })} className="fe-input mt-1"/>
                    )}
                  </div>
                ))}
              </div>
              <div className="mt-6 flex justify-end gap-3">
                <button type="button" onClick={() => { setShow(false); setEditingRow(null); }} className="fe-btn-secondary">Cancel</button>
                <button type="submit" className="fe-btn-primary">{editingRow ? "Save changes" : "Save"}</button>
              </div>
            </form>
          </div>
        )}
      </div>
    );
  };
}
