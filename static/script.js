const API_BASE = '';
let jwtToken = null;
let telegramBotUsername = 'your_bot';  // По умолчанию

// Загружаем конфигурацию бота при старте
async function loadBotConfig() {
    try {
        const response = await fetch('/config/bot');
        if (response.ok) {
            const data = await response.json();
            telegramBotUsername = data.bot_username || 'your_bot';
            updateTelegramBotLink();
        }
    } catch (err) {
        // Silent fail
    }
}

function updateTelegramBotLink() {
    const link = document.getElementById('telegramBotLink');
    if (link) {
        link.href = `https://t.me/${telegramBotUsername}`;
        link.textContent = `Открыть бота @${telegramBotUsername}`;
    }
}

// ========== Утилиты ==========

/**
 * Экранирование HTML для защиты от XSS
 */
function escapeHtml(str) {
    const div = document.createElement('div');
    div.appendChild(document.createTextNode(str));
    return div.innerHTML;
}

/**
 * Достаёт текст ошибки из тела ответа FastAPI.
 *
 * Причина лежит в `detail`: строка для бизнес-ошибок и список объектов для
 * ошибок валидации (422). Раньше `throw` стоял внутри `try` с пустым
 * `catch`, поэтому разобранный `detail` терялся и пользователь видел сырой JSON.
 */
function extractErrorMessage(errorText) {
    try {
        const { detail } = JSON.parse(errorText);
        if (typeof detail === 'string') return detail;
        if (Array.isArray(detail)) {
            const messages = detail
                .map(item => item && item.msg)
                .filter(Boolean);
            if (messages.length) return messages.join('; ');
        }
    } catch {
        // Ответ не JSON — показываем как есть
    }
    return errorText;
}

/**
 * Универсальный API клиент с обработкой ошибок
 */
async function apiCall(path, options = {}) {
    const headers = { 'Content-Type': 'application/json' };
    if (jwtToken) headers['Authorization'] = `Bearer ${jwtToken}`;
    
    const response = await fetch(API_BASE + path, { ...options, headers });
    
    // Обработка 401: протухший токен — выходим и просим войти заново,
    // ошибочные учётные данные при входе — просто показываем причину.
    if (response.status === 401) {
        if (jwtToken) {
            logout();
            alert('Сессия истекла. Войдите заново.');
            throw new Error('Сессия истекла. Войдите заново.');
        }
        throw new Error(extractErrorMessage(await response.text()));
    }
    
    if (!response.ok) {
        throw new Error(extractErrorMessage(await response.text()));
    }
    
    // Пустой ответ
    if (response.status === 204) return null;
    
    return response.json();
}

/**
 * Показать индикатор загрузки на элементе
 */
function setLoading(elementId, loading) {
    const el = document.getElementById(elementId);
    if (!el) return;
    if (loading) {
        el.dataset.loading = 'true';
    } else {
        delete el.dataset.loading;
    }
}

/**
 * Показывает ошибку под формой.
 *
 * У блоков ошибок класс `hidden` (`display: none !important`), поэтому одного
 * `textContent` мало — без снятия класса сообщение никогда не видно.
 */
function showError(elementId, message) {
    const el = document.getElementById(elementId);
    if (!el) return;
    el.textContent = message;
    el.classList.remove('hidden');
}

function clearError(elementId) {
    const el = document.getElementById(elementId);
    if (!el) return;
    el.textContent = '';
    el.classList.add('hidden');
}

// ========== Модальные окна ==========

function showLoginModal() {
    document.getElementById('loginModal').classList.add('active');
    document.getElementById('loginUsername').focus();
}

function showRegisterModal() {
    document.getElementById('registerModal').classList.add('active');
    // Заблокированный код из ссылки не трогаем — сразу переходим к логину
    const inviteInput = document.getElementById('regInviteCode');
    const target = inviteInput.readOnly
        ? document.getElementById('regUsername')
        : inviteInput;
    target.focus();
}

/**
 * Поле «Код приглашения» в форме регистрации.
 *
 * Код, пришедший из ссылки-приглашения, показываем, но редактировать не даём:
 * `locked=true` делает поле read-only. При обычной регистрации поле остаётся
 * редактируемым (`locked=false`).
 */
function setInviteCode(code, locked) {
    const input = document.getElementById('regInviteCode');
    input.value = code;
    input.readOnly = locked;
    input.title = locked ? 'Код приглашения из ссылки — изменить нельзя' : '';
}

/**
 * Ссылка-приглашение вида /?invite=<код>: сразу открываем регистрацию
 * с уже заполненным и заблокированным кодом.
 */
function applyInviteFromUrl() {
    const inviteCode = new URLSearchParams(window.location.search).get('invite');
    if (!inviteCode) return;
    // Уже вошли — форма регистрации не открывается. Говорим об этом прямо,
    // иначе переход по ссылке выглядит как «ничего не произошло».
    if (jwtToken) {
        alert(
            'Вы уже вошли в аккаунт, поэтому форма регистрации не открыта. ' +
            'Ссылка-приглашение предназначена для нового пользователя.'
        );
        return;
    }
    setInviteCode(inviteCode.trim(), true);
    showRegisterModal();
}

function showTelegramLinkModal() {
    document.getElementById('telegramLinkModal').classList.add('active');
    document.getElementById('telegramCodeResult').classList.add('hidden');
}

function closeModal(modalId) {
    document.getElementById(modalId).classList.remove('active');
}

function switchToRegister(e) {
    e.preventDefault();
    closeModal('loginModal');
    showRegisterModal();
}

function switchToLogin(e) {
    e.preventDefault();
    closeModal('registerModal');
    showLoginModal();
}

// Закрытие по клику вне окна
document.querySelectorAll('.modal').forEach(modal => {
    modal.addEventListener('click', (e) => {
        if (e.target === modal) {
            modal.classList.remove('active');
        }
    });
});

// ========== Навигация ==========

function showApp(username) {
    document.getElementById('landingPage').classList.add('hidden');
    document.getElementById('appView').classList.remove('hidden');
    document.getElementById('userName').textContent = escapeHtml(username);
}

function showLanding() {
    document.getElementById('landingPage').classList.remove('hidden');
    document.getElementById('appView').classList.add('hidden');
}

// ========== Аутентификация ==========

/**
 * Вход по логину и паролю: сохраняет токен и открывает кабинет.
 *
 * Используется и формой входа, и регистрацией — после неё пользователь
 * сразу попадает в кабинет, а не в окно входа с просьбой ввести пароль снова.
 */
async function signIn(username, password) {
    const data = await apiCall('/auth/token', {
        method: 'POST',
        body: JSON.stringify({ username, password })
    });

    jwtToken = data.access_token;
    localStorage.setItem('jwt', jwtToken);
    localStorage.setItem('username', username);

    showApp(username);
    loadBalance();
    loadWireGuard();
    loadVless();
    loadInvites();
}

async function login() {
    const username = document.getElementById('loginUsername').value.trim();
    const password = document.getElementById('loginPassword').value;
    
    if (!username || !password) {
        showError('loginError', 'Заполните все поля');
        return;
    }
    
    setLoading('loginBtn', true);
    clearError('loginError');
    
    try {
        await signIn(username, password);

        closeModal('loginModal');
        
        // Очистка формы
        document.getElementById('loginUsername').value = '';
        document.getElementById('loginPassword').value = '';
        clearError('loginError');
    } catch (err) {
        showError('loginError', err.message);
    } finally {
        setLoading('loginBtn', false);
    }
}

async function register() {
    const inviteCode = document.getElementById('regInviteCode').value.trim();
    const username = document.getElementById('regUsername').value.trim();
    const password = document.getElementById('regPassword').value;
    
    if (!inviteCode || !username || !password) {
        showError('registerError', 'Заполните обязательные поля');
        return;
    }

    // Границы как в схеме UserRegisterRequest: длину проверяем до запроса,
    // иначе 422 приходит списком и объяснить его пользователю тяжело.
    if (username.length < 3 || username.length > 100) {
        showError('registerError', 'Логин должен быть от 3 до 100 символов');
        return;
    }
    
    if (password.length < 6) {
        showError('registerError', 'Пароль должен быть не менее 6 символов');
        return;
    }
    
    setLoading('registerBtn', true);
    clearError('registerError');
    
    try {
        const result = await apiCall('/auth/register', {
            method: 'POST',
            body: JSON.stringify({
                invite_code: inviteCode,
                username,
                password
            })
        });
        
        const linked = result && result.message === 'Credentials linked';
        closeModal('registerModal');

        // Код из ссылки-приглашения уже применён — убираем его из адреса
        if (window.location.search) {
            window.history.replaceState({}, '', window.location.pathname);
        }

        // Очистка формы: снимаем блокировку кода из пригласительной ссылки
        setInviteCode('', false);
        document.getElementById('regUsername').value = '';
        document.getElementById('regPassword').value = '';
        clearError('registerError');

        // Сразу входим теми же данными: повторный ввод пароля после
        // регистрации только раздражает.
        try {
            await signIn(username, password);
        } catch (err) {
            // Аккаунт уже создан — второй раз регистрироваться не нужно
            document.getElementById('loginUsername').value = username;
            showLoginModal();
            showError('loginError', 'Аккаунт создан, но войти автоматически не удалось. Войдите вручную.');
            return;
        }

        alert(linked
            ? '✅ Логин и пароль привязаны к аккаунту — вы вошли.'
            : '✅ Регистрация успешна! Вы вошли в кабинет.\n\nПривяжите Telegram кнопкой «📱 Привязать Telegram».');
    } catch (err) {
        showError('registerError', err.message);
    } finally {
        setLoading('registerBtn', false);
    }
}

function logout() {
    jwtToken = null;
    localStorage.removeItem('jwt');
    localStorage.removeItem('username');
    // Приглашение по ссылке уже отработало — форма регистрации начинается заново
    setInviteCode('', false);
    showLanding();
}

// ========== Привязка Telegram ==========

async function showTelegramLink() {
    showTelegramLinkModal();
}

async function generateTelegramCode() {
    setLoading('generateCodeBtn', true);
    document.getElementById('telegramError').textContent = '';
    
    try {
        const result = await apiCall('/telegram/connect', { method: 'POST' });
        document.getElementById('telegramCode').textContent = result.code;
        document.getElementById('telegramCodeResult').classList.remove('hidden');
        // Ссылка открывает бота с /start <код> — привязка произойдёт сама
        if (result.deep_link) {
            const link = document.getElementById('telegramBotLink');
            if (link) {
                link.href = result.deep_link;
                link.textContent = `Открыть бота @${result.bot_username} и привязать`;
            }
        }
    } catch (err) {
        document.getElementById('telegramError').textContent = err.message;
    } finally {
        setLoading('generateCodeBtn', false);
    }
}

// ========== Баланс ==========

async function loadBalance() {
    try {
        const balanceData = await apiCall('/billing/balance');
        const balanceEl = document.getElementById('balanceDisplay');
        if (balanceEl) {
            balanceEl.textContent = `💰 ${balanceData.balance_stars.toFixed(1)} ⭐️`;
        }
    } catch (err) {
        // Silent fail for balance
    }
}

async function loadWireGuard() {
    try {
        const services = await apiCall('/wireguard');
        const container = document.getElementById('wgServicesList');
        container.innerHTML = '';
        
        if (!services.length) {
            container.innerHTML = '<p>Нет услуг NuxGuard. Создайте первую.</p>';
            return;
        }
        
        for (let s of services) {
            const div = document.createElement('div');
            div.className = 'wg-service';
            
            div.innerHTML = `
                <strong>${escapeHtml(s.name)}</strong><br>
                Осталось дней: <span class="days">${s.days_left}</span><br>
                Адрес: <code>${escapeHtml(s.address)}</code><br>
                Публичный ключ: <code>${escapeHtml(s.public_key)}</code>
            `;
            
            // Кнопка скачивания
            const downloadBtn = document.createElement('button');
            downloadBtn.className = 'small';
            downloadBtn.textContent = 'Скачать конфиг';
            downloadBtn.onclick = async () => {
                try {
                    const response = await fetch(`/wireguard/${s.id}/config`, {
                        headers: { 'Authorization': `Bearer ${jwtToken}` }
                    });
                    
                    if (response.ok) {
                        const blob = await response.blob();
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url;
                        a.download = `nuxguard_${escapeHtml(s.name)}.conf`;
                        a.click();
                        URL.revokeObjectURL(url);
                    } else {
                        alert('Ошибка скачивания');
                    }
                } catch (err) {
                    alert('Ошибка: ' + err.message);
                }
            };
            
            // Кнопка удаления
            const deleteBtn = document.createElement('button');
            deleteBtn.className = 'small';
            deleteBtn.textContent = 'Удалить';
            deleteBtn.onclick = async () => {
                if (confirm('Удалить услугу?')) {
                    try {
                        await apiCall(`/wireguard/${s.id}`, { method: 'DELETE' });
                        loadWireGuard();
                    } catch (err) {
                        alert('Ошибка удаления: ' + err.message);
                    }
                }
            };
            
            div.appendChild(downloadBtn);
            div.appendChild(deleteBtn);
            container.appendChild(div);
        }
    } catch (err) {
        document.getElementById('wgServicesList').innerHTML = 
            `<span class="error">Ошибка загрузки: ${escapeHtml(err.message)}</span>`;
    }
}

async function createWireguard() {
    const name = document.getElementById('wgName').value.trim();
    
    setLoading('createWgBtn', true);
    
    try {
        // Название необязательно: пустое — сервер придумает забавное сам
        const data = await apiCall('/wireguard', {
            method: 'POST',
            body: JSON.stringify(name ? { name } : {})
        });
        
        document.getElementById('createResult').innerHTML =
            `<span style="color:green">Услуга «${escapeHtml(data.name)}» создана</span>`;
        loadWireGuard();
        document.getElementById('wgName').value = '';
        
        setTimeout(() => {
            document.getElementById('createResult').innerHTML = '';
        }, 3000);
    } catch (err) {
        document.getElementById('createResult').innerHTML = 
            `<span class="error">Ошибка: ${escapeHtml(err.message)}</span>`;
    } finally {
        setLoading('createWgBtn', false);
    }
}

// ========== NuxVLESS ==========

async function loadVless() {
    try {
        const services = await apiCall('/remnawave');
        const container = document.getElementById('vlessServicesList');
        container.innerHTML = '';

        if (!services.length) {
            container.innerHTML = '<p>Нет подписок NuxVLESS. Создайте первую.</p>';
            return;
        }

        for (let s of services) {
            const div = document.createElement('div');
            div.className = 'wg-service';

            div.innerHTML = `
                <strong>${escapeHtml(s.name)}</strong><br>
                Осталось дней: <span class="days">${s.days_left}</span><br>
                ${s.link ? `<a href="${escapeHtml(s.link)}" target="_blank">🔗 Ссылка на подписку</a>` : '<span class="hint">Ссылка недоступна</span>'}
            `;

            const deleteBtn = document.createElement('button');
            deleteBtn.className = 'small';
            deleteBtn.textContent = 'Удалить';
            deleteBtn.onclick = async () => {
                if (confirm('Удалить подписку?')) {
                    try {
                        await apiCall(`/remnawave/${s.id}`, { method: 'DELETE' });
                        loadVless();
                    } catch (err) {
                        alert('Ошибка удаления: ' + err.message);
                    }
                }
            };

            div.appendChild(deleteBtn);
            container.appendChild(div);
        }
    } catch (err) {
        document.getElementById('vlessServicesList').innerHTML =
            `<span class="error">Ошибка загрузки: ${escapeHtml(err.message)}</span>`;
    }
}

async function createVless() {
    const name = document.getElementById('vlessName').value.trim();

    setLoading('createVlessBtn', true);

    try {
        // Название необязательно: пустое — сервер придумает забавное сам
        const data = await apiCall('/remnawave', {
            method: 'POST',
            body: JSON.stringify(name ? { name } : {})
        });

        document.getElementById('createVlessResult').innerHTML =
            `<span style="color:green">Подписка «${escapeHtml(data.name)}» создана</span>`;
        loadVless();
        document.getElementById('vlessName').value = '';

        setTimeout(() => {
            document.getElementById('createVlessResult').innerHTML = '';
        }, 3000);
    } catch (err) {
        document.getElementById('createVlessResult').innerHTML =
            `<span class="error">Ошибка: ${escapeHtml(err.message)}</span>`;
    } finally {
        setLoading('createVlessBtn', false);
    }
}

// ========== Инвайты ==========

async function copyToClipboard(text) {
    try {
        await navigator.clipboard.writeText(text);
        alert('✅ Ссылка скопирована');
    } catch (err) {
        // Clipboard API может быть недоступен (http, старый браузер)
        alert('Не удалось скопировать автоматически. Ссылка:\n' + text);
    }
}

/**
 * Ссылка на регистрацию по инвайту: с сервера приходит готовая,
 * локальный fallback — для старых ответов без поля registration_url.
 */
function inviteLink(inv) {
    return inv.registration_url ||
        `${window.location.origin}/?invite=${encodeURIComponent(inv.code)}`;
}

async function loadInvites() {
    try {
        const invites = await apiCall('/invites');
        const container = document.getElementById('invitesList');
        container.innerHTML = '';
        
        if (invites.length === 0) {
            container.innerHTML = '<p>Нет созданных инвайтов.</p>';
            return;
        }
        
        for (let inv of invites) {
            const div = document.createElement('div');
            div.className = 'service';
            
            const used = inv.used_by_user_id 
                ? `✅ Использован (user ${inv.used_by_user_id})` 
                : '🟢 Не использован';
            const link = inviteLink(inv);
            
            div.innerHTML = `
                ${used}<br>
                Создан: ${new Date(inv.created_at).toLocaleString()}<br>
                <strong>Ссылка для друга:</strong>
                <a href="${escapeHtml(link)}" target="_blank" rel="noopener">${escapeHtml(link)}</a>
            `;
            
            const copyBtn = document.createElement('button');
            copyBtn.textContent = '📋 Скопировать ссылку';
            copyBtn.onclick = () => copyToClipboard(link);
            div.appendChild(document.createElement('br'));
            div.appendChild(copyBtn);
            
            container.appendChild(div);
        }
    } catch (err) {
        document.getElementById('invitesList').innerHTML = 
            `<span class="error">Ошибка загрузки: ${escapeHtml(err.message)}</span>`;
    }
}

async function createInvite() {
    setLoading('createInviteBtn', true);
    
    try {
        const invite = await apiCall('/invites', { method: 'POST' });
        loadInvites();
        const link = invite ? inviteLink(invite) : '';
        alert(`✅ Инвайт создан!\n\nОтправьте другу ссылку — он зарегистрируется и привяжет Telegram:\n${link}`);
    } catch (err) {
        alert('Ошибка: ' + err.message);
    } finally {
        setLoading('createInviteBtn', false);
    }
}

// ========== Обработчики событий ==========

document.getElementById('loginBtn').onclick = login;
document.getElementById('registerBtn').onclick = register;
document.getElementById('logoutBtn').onclick = logout;
document.getElementById('createWgBtn').onclick = createWireguard;
document.getElementById('createVlessBtn').onclick = createVless;
document.getElementById('refreshInvitesBtn').onclick = loadInvites;
document.getElementById('createInviteBtn').onclick = createInvite;
document.getElementById('generateCodeBtn').onclick = generateTelegramCode;

// Enter для логина
document.getElementById('loginPassword').onkeypress = (e) => {
    if (e.key === 'Enter') login();
};

document.getElementById('regPassword').onkeypress = (e) => {
    if (e.key === 'Enter') register();
};

document.getElementById('wgName').onkeypress = (e) => {
    if (e.key === 'Enter') createWireguard();
};

document.getElementById('vlessName').onkeypress = (e) => {
    if (e.key === 'Enter') createVless();
};

// ESC для закрытия модалок
document.onkeydown = (e) => {
    if (e.key === 'Escape') {
        document.querySelectorAll('.modal.active').forEach(modal => {
            modal.classList.remove('active');
        });
    }
};

// ========== Инструкции ==========

function openInstructions() {
    document.getElementById('instructionsModal').classList.add('active');
}

function showInstructionTab(tabName) {
    // Скрыть все табы
    document.querySelectorAll('.instruction-tab').forEach(tab => {
        tab.classList.remove('active');
    });
    document.querySelectorAll('.instructions-tabs .tab-btn').forEach(btn => {
        btn.classList.remove('active');
    });

    // Показать нужный таб
    document.getElementById(`instruction-${tabName}`).classList.add('active');
    
    // Активировать кнопку
    const buttons = document.querySelectorAll('.instructions-tabs .tab-btn');
    const tabIndex = { guard: 0, payment: 1 }[tabName];
    if (buttons[tabIndex]) buttons[tabIndex].classList.add('active');
}

// ========== Восстановление сессии ==========

const savedToken = localStorage.getItem('jwt');
const savedUsername = localStorage.getItem('username');

if (savedToken && savedUsername) {
    jwtToken = savedToken;
    showApp(savedUsername);
    loadBotConfig();
    loadBalance().catch(() => {});
    loadWireGuard().catch(() => {});
    loadVless().catch(() => {});
    loadInvites().catch(() => {});
} else {
    showLanding();
    loadBotConfig();
}

// Приглашение по ссылке /?invite=<код> открывает форму регистрации
applyInviteFromUrl();
