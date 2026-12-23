// 对话历史：列表、详情、删除与格式化
async function loadHistory() {
    try {
        const resp = await fetch(API_BASE + '/memory/sessions');
        if (!resp.ok) throw new Error('加载失败');
        const data = await resp.json();
        return data.sessions || [];
    } catch (e) {
        console.error('加载历史失败:', e);
        return [];
    }
}

async function loadSessionDetail(sessionId) {
    try {
        const resp = await fetch(API_BASE + '/memory/sessions/' + sessionId);
        if (!resp.ok) throw new Error('加载失败');
        return await resp.json();
    } catch (e) {
        console.error('加载会话详情失败:', e);
        return null;
    }
}

async function showHistoryModal() {
    document.getElementById('historyModal').classList.add('show');
    refreshHistory();
}

function closeHistoryModal() {
    document.getElementById('historyModal').classList.remove('show');
}

async function refreshHistory() {
    const list = document.getElementById('historyList');
    list.innerHTML = '<div style="text-align:center;color:var(--text-muted);padding:40px;">⏳ 加载中...</div>';
    const sessions = await loadHistory();
    if (sessions.length === 0) {
        list.innerHTML = '<div style="text-align:center;color:var(--text-muted);padding:40px;">📭 暂无对话记录</div>';
        return;
    }
    list.innerHTML = sessions.map(s => `
        <div class="history-item" onclick="viewSession('${s.id}')"
             style="padding:14px;border:1px solid var(--border-light);border-radius:12px;margin-bottom:10px;cursor:pointer;background:var(--bg-secondary);transition:all 0.2s;">
            <div style="font-weight:600;font-size:14px;color:var(--text-primary);margin-bottom:4px;">
                ${escapeHtml(s.title)}
            </div>
            <div style="font-size:12px;color:var(--text-muted);display:flex;gap:12px;">
                <span>💬 ${s.msg_count} 条</span>
                <span>🕐 ${formatTime(s.updated_at)}</span>
            </div>
        </div>
    `).join('');
}

async function viewSession(sessionId) {
    const detail = await loadSessionDetail(sessionId);
    if (!detail) return;

    const list = document.getElementById('historyList');
    let html = '<div style="margin-bottom:12px;">';
    html += `<button class="btn" onclick="refreshHistory()" style="font-size:12px;padding:6px 12px;">⬅ 返回列表</button>`;
    html += ` <span style="font-weight:600;font-size:14px;">${escapeHtml(detail.title)}</span>`;
    html += '</div><hr style="border:none;border-top:1px solid var(--border-light);margin:8px 0;">';

    for (const msg of detail.messages) {
        const isUser = msg.role === 'user';
        html += `<div style="margin:8px 0;padding:10px 14px;border-radius:10px;background:${isUser ? 'rgba(8,145,178,0.06)' : 'var(--bg-card-solid)'};border:1px solid var(--border-light);">
            <div style="font-size:11px;color:var(--text-muted);margin-bottom:4px;">
                ${isUser ? '👤 我' : '🤖 助手'} · ${formatTime(msg.timestamp)}
                ${msg.intent ? `<span class="tag tag-${getIntentType(msg.intent)}" style="font-size:10px;margin-left:6px;">${getIntentName(msg.intent)}</span>` : ''}
            </div>
            <div style="font-size:13px;line-height:1.6;color:var(--text-primary);white-space:pre-wrap;word-break:break-word;">${escapeHtml(msg.content)}</div>
        </div>`;
    }

    html += '<div style="text-align:center;margin-top:12px;">';
    html += `<button class="btn btn-danger" onclick="deleteSession('${sessionId}')" style="font-size:12px;">🗑️ 删除此会话</button>`;
    html += '</div>';

    list.innerHTML = html;
}

async function deleteSession(sessionId) {
    if (!confirm('确定要删除此会话吗？')) return;
    try {
        await fetch(API_BASE + '/memory/sessions/' + sessionId, { method: 'DELETE' });
        refreshHistory();
    } catch (e) {
        alert('删除失败');
    }
}

async function clearAllHistory() {
    if (!confirm('确定要清空所有对话记录吗？此操作不可恢复。')) return;
    try {
        await fetch(API_BASE + '/memory/sessions', { method: 'DELETE' });
        refreshHistory();
    } catch (e) {
        alert('清空失败');
    }
}

function formatTime(isoStr) {
    if (!isoStr) return '';
    const d = new Date(isoStr);
    return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
}
