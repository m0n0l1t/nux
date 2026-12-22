/**
 * Админская панель сайта.
 *
 * Авторизация — админский ключ из env (`ADMIN_UUID`), он уходит в заголовке
 * `X-Admin-UUID`. Ключ держим в sessionStorage: при закрытии вкладки доступ
 * сам собой пропадает, а на общем компьютере не остаётся надолго.
 */

const ADMIN_KEY_STORAGE = 'nuxAdminKey';
const PAGE_SIZE = 50;

let adminKey = '';
let usersOffset = 0;
let usersTotal = 0;
let servicesOffset = 0;
let servicesTotal = 0;

function $(id) {
    return document.getElementById(id);
}

function showError(elementId, message) {
    const el = $(elementId);
    if (!el) return;
    el.textContent = message;
    el.classList.remove('hidden');
}

function clearError(elementId) {
    const el = $(elementId);
    if (!el) return;
    el.textContent = '';
    el.classList.add('hidden');
}

function setBusy(buttonId, busy) {
    const el = $(buttonId);
    if (!el) return;
    if (busy) {
        el.dataset.loading = 'true';
        el.disabled = true;
    } else {
        delete el.dataset.loading;
        el.disabled = false;
    }
}

/** Достаёт текст ошибки из тела ответа FastAPI (поле `detail`). */
function extractErrorMessage(errorText) {
    try {
        const { detail } = JSON.parse(errorText);
        if (typeof detail === 'string') return detail;
        if (Array.isArray(detail)) {
            const messages = detail.map(item => item && item.msg).filter(Boolean);
            if (messages.length) return messages.join('; ');
        }
    } catch {
        // Ответ не JSON — показываем как есть
    }
    return errorText;
}

async function adminApi(path, options = {}) {
    const response = await fetch(path, {
        ...options,
        headers: { 'X-Admin-UUID': adminKey },
    });

    if (!response.ok) {
        const error = new Error(extractErrorMessage(await response.text()));
        error.status = response.status;
        throw error;
    }

    return response.json();
}

// ========== Авторизация ==========

async function signIn(key, options = {}) {
    const silent = Boolean(options.silent);
    adminKey = (key || '').trim();

    if (!adminKey) {
        if (!silent) showError('authError', 'Введите админский ключ');
        return false;
    }

    try {
        const stats = await adminApi('/admin/stats');
        sessionStorage.setItem(ADMIN_KEY_STORAGE, adminKey);

        clearError('authError');
        clearError('dashboardError');
        renderStats(stats);
        renderServers(stats.servers);

        $('authBlock').classList.add('hidden');
        $('dashboard').classList.remove('hidden');
        $('refreshBtn').classList.remove('hidden');
        $('logoutBtn').classList.remove('hidden');

        usersOffset = 0;
        servicesOffset = 0;
        await Promise.all([loadServices(), loadUsers()]);
        return true;
    } catch (err) {
        sessionStorage.removeItem(ADMIN_KEY_STORAGE);
        adminKey = '';
        $('dashboard').classList.add('hidden');
        $('refreshBtn').classList.add('hidden');
        $('logoutBtn').classList.add('hidden');
        $('authBlock').classList.remove('hidden');
        if (silent) {
            // Ключ из прошлой сессии больше не подходит — не подставляем его снова
            $('adminKeyInput').value = '';
        } else {
            showError('authError', err.message);
        }
        return false;
    }
}

function logout() {
    sessionStorage.removeItem(ADMIN_KEY_STORAGE);
    adminKey = '';
    usersOffset = 0;
    usersTotal = 0;
    servicesOffset = 0;
    servicesTotal = 0;

    $('adminKeyInput').value = '';
    $('userSearch').value = '';
    $('serviceSearch').value = '';
    $('serviceType').value = '';
    $('dashboard').classList.add('hidden');
    $('refreshBtn').classList.add('hidden');
    $('logoutBtn').classList.add('hidden');
    $('authBlock').classList.remove('hidden');
    clearError('dashboardError');
    $('adminKeyInput').focus();
}

/** Один обработчик для ошибок API: истёкший ключ — на экран входа. */
function handleApiError(err) {
    if (err.status === 403) {
        logout();
        showError('authError', 'Ключ больше не подходит — войдите заново');
        return;
    }
    showError('dashboardError', err.message);
}

/** Перечитывает сводку и оба списка — после действий и по кнопке «Обновить». */
async function refreshAll() {
    const stats = await adminApi('/admin/stats');
    renderStats(stats);
    renderServers(stats.servers);
    await Promise.all([loadServices(), loadUsers()]);
}

async function refresh() {
    setBusy('refreshBtn', true);
    clearError('dashboardError');

    try {
        await refreshAll();
    } catch (err) {
        handleApiError(err);
    } finally {
        setBusy('refreshBtn', false);
    }
}

// ========== Статистика ==========

function statCard(label, value, hint, tone) {
    const card = document.createElement('div');
    card.className = tone ? `stat-card ${tone}` : 'stat-card';

    const valueEl = document.createElement('div');
    valueEl.className = 'stat-value';
    valueEl.textContent = value;

    const labelEl = document.createElement('div');
    labelEl.className = 'stat-label';
    labelEl.textContent = label;

    card.append(valueEl, labelEl);

    if (hint) {
        const hintEl = document.createElement('div');
        hintEl.className = 'stat-hint';
        hintEl.textContent = hint;
        card.appendChild(hintEl);
    }

    return card;
}

function renderStats(stats) {
    const grid = $('statsGrid');
    grid.replaceChildren();

    const cards = [
        statCard(
            'Пользователи',
            String(stats.users_total),
            `активных: ${stats.users_active}, с Telegram: ${stats.users_with_telegram}`,
        ),
        statCard('Новые за 7 дней', String(stats.users_new_week)),
        statCard('Баланс пользователей', `${Number(stats.balance_total).toFixed(1)} ⭐️`),
        statCard(
            'Услуги всего',
            String(stats.services_total),
            `активных: ${stats.services_active}`,
        ),
        statCard(
            'Истекли',
            String(stats.services_expired),
            null,
            stats.services_expired > 0 ? 'warn' : '',
        ),
        statCard(
            'Скоро истекут',
            String(stats.services_expiring_soon),
            'в ближайшие 3 дня',
            stats.services_expiring_soon > 0 ? 'warn' : '',
        ),
        statCard('NuxGuard', String(stats.services_wireguard), 'активных'),
        statCard('NuxVLESS', String(stats.services_remnawave), 'активных'),
        statCard(
            'Пополнения звёздами',
            `${Number(stats.stars_total).toFixed(1)} ⭐️`,
            `платежей: ${stats.stars_payments}`,
        ),
    ];

    for (const donation of stats.donations) {
        cards.push(
            statCard(
                'Донаты',
                `${Number(donation.amount).toFixed(1)} ${donation.currency}`,
                `донатов: ${donation.count}`,
            ),
        );
    }
    if (!stats.donations.length) {
        cards.push(statCard('Донаты', '—', 'подтверждённых пока нет'));
    }

    grid.append(...cards);
}

// ========== Таблицы ==========

/**
 * Собирает таблицу из ячеек.
 *
 * Строки выводятся через `textContent` (логины приходят от пользователей,
 * вставлять их как HTML нельзя). Ячейка-элемент DOM (например, кнопка)
 * добавляется как есть.
 */
function makeTable(headers, rows, emptyText) {
    if (!rows.length) {
        const empty = document.createElement('p');
        empty.className = 'empty-row';
        empty.textContent = emptyText;
        return empty;
    }

    const table = document.createElement('table');
    table.className = 'admin-table';

    const headRow = document.createElement('tr');
    for (const header of headers) {
        const th = document.createElement('th');
        th.textContent = header;
        headRow.appendChild(th);
    }

    const thead = document.createElement('thead');
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement('tbody');
    for (const row of rows) {
        const tr = document.createElement('tr');
        for (const cell of row) {
            const td = document.createElement('td');
            if (cell instanceof Node) {
                td.appendChild(cell);
            } else {
                td.textContent = cell;
            }
            tr.appendChild(td);
        }
        tbody.appendChild(tr);
    }
    table.appendChild(tbody);

    return table;
}

function renderServers(servers) {
    const rows = servers.map(server => [
        server.ip,
        `${server.active_services} / ${server.max_services}`,
        server.is_active ? '✅ активен' : '⏸ выключен',
        server.api_url || '—',
    ]);

    $('serversWrap').replaceChildren(
        makeTable(['IP', 'Услуги', 'Статус', 'Amnesia API'], rows, 'Серверов пока нет'),
    );
}

function formatDate(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
}

function renderUsers(users) {
    const rows = users.map(user => [
        String(user.id),
        user.username || '—',
        user.telegram_id ? String(user.telegram_id) : '—',
        `${user.services_active} / ${user.services_total}`,
        `${Number(user.balance_stars || 0).toFixed(1)} ⭐️`,
        user.invite_code_used || '—',
        formatDate(user.created_at),
    ]);

    $('usersWrap').replaceChildren(
        makeTable(
            ['ID', 'Логин', 'Telegram', 'Услуги (активн./всего)', 'Баланс', 'Инвайт', 'Создан'],
            rows,
            'Ничего не найдено',
        ),
    );
}

function renderPager() {
    const shownTo = Math.min(usersOffset + PAGE_SIZE, usersTotal);
    $('pageInfo').textContent = usersTotal
        ? `Показано ${usersOffset + 1}–${shownTo} из ${usersTotal}`
        : 'Пользователей нет';
    $('prevPageBtn').disabled = usersOffset <= 0;
    $('nextPageBtn').disabled = usersOffset + PAGE_SIZE >= usersTotal;
}

// ========== Услуги ==========

function serviceTypeLabel(type) {
    if (type === 'wireguard') return 'NuxGuard';
    if (type === 'remnawave') return 'NuxVLESS';
    return type || '—';
}

function ownerLabel(service) {
    if (service.username) return service.username;
    if (service.telegram_id) return `tg:${service.telegram_id}`;
    return `ID ${service.user_id}`;
}

function renderServices(services) {
    const rows = services.map(service => {
        const deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn-small btn-danger';
        deleteBtn.textContent = '🗑 Удалить';
        deleteBtn.onclick = () => deleteService(service, deleteBtn);

        return [
            String(service.id),
            ownerLabel(service),
            serviceTypeLabel(service.service_type),
            service.name,
            service.days_left > 0 ? `${service.days_left} дн.` : 'истекла',
            service.server_ip || '—',
            deleteBtn,
        ];
    });

    $('servicesWrap').replaceChildren(
        makeTable(
            ['ID', 'Владелец', 'Тип', 'Название', 'Осталось', 'Сервер', 'Действие'],
            rows,
            'Услуг не найдено',
        ),
    );
}

function renderServicesPager() {
    const shownTo = Math.min(servicesOffset + PAGE_SIZE, servicesTotal);
    $('servicesPageInfo').textContent = servicesTotal
        ? `Показано ${servicesOffset + 1}–${shownTo} из ${servicesTotal}`
        : 'Услуг нет';
    $('servicesPrevBtn').disabled = servicesOffset <= 0;
    $('servicesNextBtn').disabled = servicesOffset + PAGE_SIZE >= servicesTotal;
}

async function loadServices() {
    clearError('dashboardError');

    const params = new URLSearchParams({
        limit: String(PAGE_SIZE),
        offset: String(servicesOffset),
    });
    const search = $('serviceSearch').value.trim();
    if (search) params.set('search', search);
    const type = $('serviceType').value;
    if (type) params.set('service_type', type);

    try {
        const data = await adminApi(`/admin/services?${params.toString()}`);
        servicesTotal = data.total;

        // После удаления последней услуги на странице возвращаемся на пару
        // страниц назад, чтобы не смотреть на пустую таблицу.
        if (!data.services.length && servicesOffset > 0) {
            servicesOffset = Math.max(0, servicesOffset - PAGE_SIZE);
            return loadServices();
        }

        renderServices(data.services);
        renderServicesPager();
    } catch (err) {
        handleApiError(err);
    }
}

async function deleteService(service, button) {
    const title = service.name || `#${service.id}`;
    const confirmed = confirm(
        `Удалить услугу «${title}»?\n\n` +
        'Она пропадёт из базы и из внешнего сервиса. Действие необратимо.',
    );
    if (!confirmed) return;

    if (button) button.disabled = true;
    try {
        await adminApi(`/admin/services/${service.id}`, { method: 'DELETE' });
        await refreshAll();
    } catch (err) {
        handleApiError(err);
    } finally {
        if (button) button.disabled = false;
    }
}

function searchServices() {
    servicesOffset = 0;
    loadServices();
}

function servicesPrevPage() {
    servicesOffset = Math.max(0, servicesOffset - PAGE_SIZE);
    loadServices();
}

function servicesNextPage() {
    servicesOffset += PAGE_SIZE;
    loadServices();
}

// ========== Пользователи ==========

async function loadUsers() {
    clearError('dashboardError');

    const params = new URLSearchParams({
        limit: String(PAGE_SIZE),
        offset: String(usersOffset),
    });
    const search = $('userSearch').value.trim();
    if (search) params.set('search', search);

    try {
        const data = await adminApi(`/admin/users?${params.toString()}`);
        usersTotal = data.total;
        renderUsers(data.users);
        renderPager();
    } catch (err) {
        handleApiError(err);
    }
}

function searchUsers() {
    usersOffset = 0;
    loadUsers();
}

function prevPage() {
    usersOffset = Math.max(0, usersOffset - PAGE_SIZE);
    loadUsers();
}

function nextPage() {
    usersOffset += PAGE_SIZE;
    loadUsers();
}

// ========== Обработчики ==========

$('authBtn').onclick = async () => {
    setBusy('authBtn', true);
    clearError('authError');
    try {
        await signIn($('adminKeyInput').value);
    } finally {
        setBusy('authBtn', false);
    }
};

$('adminKeyInput').onkeydown = (event) => {
    if (event.key === 'Enter') $('authBtn').click();
};

$('refreshBtn').onclick = refresh;
$('logoutBtn').onclick = logout;
$('searchBtn').onclick = searchUsers;
$('prevPageBtn').onclick = prevPage;
$('nextPageBtn').onclick = nextPage;
$('searchServicesBtn').onclick = searchServices;
$('serviceType').onchange = searchServices;
$('servicesPrevBtn').onclick = servicesPrevPage;
$('servicesNextBtn').onclick = servicesNextPage;

$('userSearch').onkeydown = (event) => {
    if (event.key === 'Enter') searchUsers();
};

$('serviceSearch').onkeydown = (event) => {
    if (event.key === 'Enter') searchServices();
};

// Восстанавливаем доступ, если ключ ещё лежит в этой вкладке
const savedKey = sessionStorage.getItem(ADMIN_KEY_STORAGE);
if (savedKey) {
    $('adminKeyInput').value = savedKey;
    signIn(savedKey, { silent: true });
} else {
    $('adminKeyInput').focus();
}
