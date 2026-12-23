// 主交互：消息渲染、流式响应、意图与状态

let isLoading = false;
let intents = [];

const messagesContainer = document.getElementById('messagesContainer');
const messageInput = document.getElementById('messageInput');
const sendBtn = document.getElementById('sendBtn');
const charCount = document.getElementById('charCount');
const welcomeMessage = document.getElementById('welcomeMessage');
const statusDot = document.getElementById('statusDot');
const statusText = document.getElementById('statusText');

// API 基础路径
const API_BASE = (function() {
    // /ui 下访问时走同源；直接打开文件时指向本地服务
    const path = window.location.pathname;
    if (path.startsWith('/ui/') || path === '/ui' || path === '/ui/index.html') {
        return ''; // 同源代理
    }
    return 'http://localhost:8000';
})();

document.addEventListener('DOMContentLoaded', function() {
    messageInput.addEventListener('input', updateCharCount);
    messageInput.addEventListener('input', updateSendBtnState);
    loadIntents();
    checkServiceStatus();
    // 打开网页自动获取 GPS 定位
    setTimeout(autoGetGPS, 500);
});

function updateCharCount() {
    const length = messageInput.value.length;
    charCount.textContent = length;
    charCount.style.color = length > 450 ? '#dc2626' : '';
}

function updateSendBtnState() {
    sendBtn.disabled = !messageInput.value.trim() || isLoading;
}

function handleKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
    }
}

function getCurrentTime() {
    return new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
}

function scrollToBottom() {
    setTimeout(() => { messagesContainer.scrollTop = messagesContainer.scrollHeight; }, 100);
}

function addMessage(type, content, intent = null) {
    const messageDiv = document.createElement('div');
    messageDiv.className = `message-item ${type}`;
    const time = getCurrentTime();

    let intentHtml = '';
    if (intent && intent !== 'unknown') {
        intentHtml = `<div class="message-intent"><span class="tag tag-${getIntentType(intent)}">● ${getIntentName(intent)}</span></div>`;
    }

    messageDiv.innerHTML = `
        <div class="message-avatar ${type}">${type === 'user' ? '👤' : '🤖'}</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">${type === 'user' ? '我' : '旅游助手'}</span>
                <span class="message-time">${time}</span>
            </div>
            <div class="message-text">
                <div class="text-content">${content}</div>
                ${intentHtml}
            </div>
        </div>
    `;

    messagesContainer.appendChild(messageDiv);
    if (welcomeMessage) welcomeMessage.style.display = 'none';
    scrollToBottom();
}

function showLoading() {
    const loadingDiv = document.createElement('div');
    loadingDiv.className = 'message-item assistant';
    loadingDiv.id = 'loadingMessage';
    loadingDiv.innerHTML = `
        <div class="message-avatar assistant">🤖</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">旅游助手</span>
                <span class="message-time">${getCurrentTime()}</span>
            </div>
            <div class="message-text">
                <div class="loading-dots"><span></span><span></span><span></span></div>
            </div>
        </div>
    `;
    messagesContainer.appendChild(loadingDiv);
    scrollToBottom();
}

function hideLoading() {
    const el = document.getElementById('loadingMessage');
    if (el) el.remove();
}

async function sendMessage() {
    const message = messageInput.value.trim();
    if (!message || isLoading) return;

    messageInput.value = '';
    updateCharCount();
    updateSendBtnState();
    addMessage('user', message);

    isLoading = true;

    // 助手消息占位与加载动画
    const assistantDiv = document.createElement('div');
    assistantDiv.className = 'message-item assistant';
    const time = getCurrentTime();
    assistantDiv.innerHTML = `
        <div class="message-avatar assistant">🤖</div>
        <div class="message-content">
            <div class="message-header">
                <span class="message-name">旅游助手</span>
                <span class="message-time">${time}</span>
            </div>
            <div class="message-text">
                <div class="loading-dots"><span></span><span></span><span></span></div>
                <div class="text-content" id="streamContent" style="display:none"></div>
                <div class="message-intent" id="streamIntent"></div>
            </div>
        </div>
    `;
    messagesContainer.appendChild(assistantDiv);
    if (welcomeMessage) welcomeMessage.style.display = 'none';
    scrollToBottom();

    const loadingDots = assistantDiv.querySelector('.loading-dots');
    const contentDiv = assistantDiv.querySelector('#streamContent');
    const intentDiv = assistantDiv.querySelector('#streamIntent');

    const body = {
             message: message,
             gps_lat: window._cachedGPS?.lat,
             gps_lng: window._cachedGPS?.lng,
             address: {
                 province: window._cachedAddress?.province || '',
                 city: window._cachedAddress?.city || '', // 后端核心使用的「市」字段
                 district: window._cachedAddress?.district || '',
                 street: window._cachedAddress?.street || '',
                 fullAddress: window._cachedAddress?.fullAddress || ''
             }
         };
    try {
        const response = await fetch(API_BASE + '/chat/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });

        if (!response.ok) throw new Error(`请求失败 (${response.status})`);

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let partialText = '';
        let finalIntent = '';
        let hasContent = false;

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop() || '';

            let currentEventType = '';
            for (const line of lines) {
                if (line.startsWith('event: ')) {
                    currentEventType = line.slice(7).trim();
                    continue;
                }
                if (line.startsWith('data: ')) {
                    try {
                        const data = JSON.parse(line.slice(6));

                        if (currentEventType === 'step') {
                            if (!hasContent) {
                                loadingDots.style.display = 'none';
                                contentDiv.style.display = '';
                                hasContent = true;
                            }
                            partialText += `\n${data.message}`;
                            contentDiv.textContent = partialText;
                            scrollToBottom();
                        } else if (currentEventType === 'partial') {
                            if (!hasContent) {
                                loadingDots.style.display = 'none';
                                contentDiv.style.display = '';
                                hasContent = true;
                            }
                            partialText += data.text;
                            contentDiv.textContent = partialText;
                            scrollToBottom();
                        } else if (currentEventType === 'done') {
                            finalIntent = data.intent || '';
                            if (finalIntent && finalIntent !== 'unknown') {
                                intentDiv.innerHTML = `<span class="tag tag-${getIntentType(finalIntent)}">● ${getIntentName(finalIntent)}</span>`;
                            }
                        } else if (currentEventType === 'error') {
                            showError(data.error || '处理失败');
                        }
                        currentEventType = '';
                    } catch (e) {
                    }
                }
            }
        }

        if (!hasContent) {
            loadingDots.style.display = 'none';
            contentDiv.style.display = '';
            contentDiv.textContent = partialText || '暂无回复';
        }
    } catch (error) {
        console.error('流式请求失败:', error);
        loadingDots.style.display = 'none';
        contentDiv.style.display = '';
        contentDiv.textContent = '请求失败: ' + (error.message || '网络错误，请确认后端服务已启动');
    } finally {
        isLoading = false;
        updateSendBtnState();
    }
}

function clearChat() {
    if (!confirm('确定要清空所有对话吗？')) return;
    const items = messagesContainer.querySelectorAll('.message-item');
    items.forEach(item => item.remove());
    if (welcomeMessage) welcomeMessage.style.display = 'flex';
}

function getIntentType(intent) {
    const map = { 'chat': 'info', 'route': 'primary', 'search': 'success', 'travel': 'warning' };
    return map[intent] || 'info';
}

function getIntentName(intent) {
    const map = { 'chat': '💬 普通聊天', 'route': '🗺️ 路线规划', 'search': '🔍 旅游搜索', 'travel': '🌍 综合规划' };
    return map[intent] || intent;
}

function getIntentExample(intent) {
    const map = {
        'chat': '你好、介绍一下自己',
        'route': '北京到上海的驾车路线、杭州到南京怎么走',
        'search': '杭州西湖有什么好玩的、西安美食推荐',
        'travel': '北京到上海的路线，顺便推荐旅游攻略'
    };
    return map[intent] || '';
}

async function loadIntents() {
    try {
        const resp = await fetch(API_BASE + '/intents');
        if (resp.ok) {
            const data = await resp.json();
            intents = data.intents;
            updateIntentsModal();
        }
    } catch (e) { console.error('加载意图失败:', e); }
}

function updateIntentsModal() {
    const content = document.getElementById('intentsContent');
    if (!content || intents.length === 0) return;
    content.innerHTML = intents.map(it => `
        <div class="intent-item">
            <div class="intent-header"><span class="tag tag-${getIntentType(it.id)}">● ${it.name}</span></div>
            <p class="intent-description">${it.description}</p>
            <div class="intent-example"><strong>示例：</strong>${it.example || getIntentExample(it.id)}</div>
        </div>
    `).join('');
}

function showIntentsModal() { document.getElementById('intentsModal').classList.add('show'); }
function closeIntentsModal() { document.getElementById('intentsModal').classList.remove('show'); }

function showError(msg) {
    document.getElementById('errorMessage').textContent = msg;
    document.getElementById('errorModal').classList.add('show');
}
function closeErrorModal() { document.getElementById('errorModal').classList.remove('show'); }

async function checkServiceStatus() {
    try {
        const resp = await fetch(API_BASE + '/health');
        if (resp.ok) {
            statusDot.classList.remove('offline');
            statusText.textContent = '服务在线';
        } else {
            statusDot.classList.add('offline');
            statusText.textContent = '服务异常';
        }
    } catch (e) {
        statusDot.classList.add('offline');
        statusText.textContent = '离线';
    }
}

window.onclick = function(e) {
    if (e.target.classList.contains('modal')) e.target.classList.remove('show');
};
