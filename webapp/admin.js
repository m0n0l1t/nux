/**
 * Админская панель сайта.
 *
 * Авторизация — админский ключ из env (`ADMIN_UUID`), он уходит в заголовке
 * `X-Admin-UUID`. Ключ держим в sessionStorage: при закрытии вкладки доступ
 * сам собой пропадает, а на общем компьютере не остаётся надолго.
 */

const ADMIN_KEY_STORAGE = 'nuxAdminKey';
// Скрытые столбцы таблиц: { раздел: [заголовки] }. Лежит в sessionStorage
// рядом с ключом — настройки не должны переживать закрытие вкладки.
const COLUMNS_STORAGE = 'nuxAdminColumns';
const PAGE_SIZE = 50;

let adminKey = '';
let usersOffset = 0;
let usersTotal = 0;
let servicesOffset = 0;
let servicesTotal = 0;
// Список внешних подписок грузится по кнопке (ходит в Amnesia/Remnawave)
let externalLoaded = false;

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
    // Заголовки из `options` (например, Content-Type) должны остаться:
    // иначе JSON-тело уйдёт без типа и FastAPI ответит 422.
    const { headers, ...rest } = options;
    const response = await fetch(path, {
        ...rest,
        headers: { 'X-Admin-UUID': adminKey, ...(headers || {}) },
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
        await Promise.all([loadServices(), loadUsers(), loadNotices()]);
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
    externalLoaded = false;
    // Скрытые столбцы — часть настроек этой сессии, вслед за ключом убираем и их
    columnPrefs = {};
    openColumnsMenus.clear();
    sessionStorage.removeItem(COLUMNS_STORAGE);

    $('adminKeyInput').value = '';
    $('userSearch').value = '';
    $('serviceSearch').value = '';
    $('serviceType').value = '';
    $('externalType').value = '';
    externalLoaded = false;
    $('externalWrap').replaceChildren();
    $('externalInfo').textContent = '';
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

/** Перечитывает сводку и все списки — после действий и по кнопке «Обновить». */
async function refreshAll() {
    const stats = await adminApi('/admin/stats');
    renderStats(stats);
    renderServers(stats.servers);
    const tasks = [loadServices(), loadUsers(), loadNotices()];
    // Внешние подписки читаются из панелей — обновляем, только если их уже показали
    if (externalLoaded) tasks.push(loadExternal());
    await Promise.all(tasks);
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
        statCard('Компьютер', String(stats.services_wireguard), 'активных'),
        statCard('Мобильный', String(stats.services_remnawave), 'активных'),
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

/** Куда рисуется таблица раздела и её меню столбцов. */
const TABLE_SECTIONS = {
    services: { wrap: 'servicesWrap', columns: 'servicesColumns' },
    servers: { wrap: 'serversWrap', columns: 'serversColumns' },
    external: { wrap: 'externalWrap', columns: 'externalColumns' },
    users: { wrap: 'usersWrap', columns: 'usersColumns' },
    notices: { wrap: 'noticesWrap', columns: 'noticesColumns' },
};

/** Открытые меню столбцов — чтобы обновление данных их не закрывало. */
const openColumnsMenus = new Set();

function loadColumnPrefs() {
    try {
        const parsed = JSON.parse(sessionStorage.getItem(COLUMNS_STORAGE) || '{}');
        return parsed && typeof parsed === 'object' ? parsed : {};
    } catch {
        return {};
    }
}

let columnPrefs = loadColumnPrefs();

function saveColumnPrefs() {
    try {
        sessionStorage.setItem(COLUMNS_STORAGE, JSON.stringify(columnPrefs));
    } catch {
        // Приватный режим: настройки просто не запомнятся
    }
}

function hiddenColumns(section) {
    const list = columnPrefs[section];
    return Array.isArray(list) ? list : [];
}

function isColumnHidden(section, header) {
    return hiddenColumns(section).includes(header);
}

/** Сколько столбцов останется видно, если спрятать `header`. */
function visibleColumnsAfter(section, headers, header) {
    return headers.filter(name => name !== header && !isColumnHidden(section, name)).length;
}

function setColumnHidden(section, header, hidden) {
    const hiddenList = hiddenColumns(section).filter(name => name !== header);
    if (hidden) hiddenList.push(header);
    if (hiddenList.length) {
        columnPrefs = { ...columnPrefs, [section]: hiddenList };
    } else {
        const rest = { ...columnPrefs };
        delete rest[section];
        columnPrefs = rest;
    }
    saveColumnPrefs();
}

function clearColumns(section) {
    const rest = { ...columnPrefs };
    delete rest[section];
    columnPrefs = rest;
    saveColumnPrefs();
}

/** Прячет/показывает столбец в готовой таблице, не перезапрашивая данные. */
function applyColumnVisibility(table, section) {
    if (!table) return;
    for (const cell of table.querySelectorAll('[data-col]')) {
        cell.classList.toggle('hidden-col', isColumnHidden(section, cell.dataset.col));
    }
}

/**
 * Меню выбора столбцов раздела.
 *
 * Галочки сняты — столбец скрыт: ячейки получают класс `hidden-col` сразу в
 * готовой таблице, а выбор запоминается в sessionStorage и переживает
 * обновление данных.
 */
function makeColumnsMenu(section, table, headers) {
    const details = document.createElement('details');
    details.className = 'columns-bar';
    details.open = openColumnsMenus.has(section);
    details.ontoggle = () => {
        if (details.open) openColumnsMenus.add(section);
        else openColumnsMenus.delete(section);
    };

    const summary = document.createElement('summary');
    details.appendChild(summary);

    const updateSummary = () => {
        const hiddenCount = headers.filter(name => isColumnHidden(section, name)).length;
        summary.textContent = hiddenCount
            ? `📊 Столбцы (скрыто: ${hiddenCount})`
            : '📊 Столбцы';
    };
    updateSummary();

    const panel = document.createElement('div');
    panel.className = 'columns-panel';

    const boxes = [];
    for (const header of headers) {
        const label = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.checked = !isColumnHidden(section, header);
        box.onchange = () => {
            // Последний столбец не прячем: пустая таблица ничего не объяснит
            if (!box.checked && visibleColumnsAfter(section, headers, header) === 0) {
                box.checked = true;
                return;
            }
            setColumnHidden(section, header, !box.checked);
            applyColumnVisibility(table, section);
            updateSummary();
        };
        label.append(box, document.createTextNode(header));
        panel.appendChild(label);
        boxes.push({ box, header });
    }

    const reset = document.createElement('button');
    reset.type = 'button';
    reset.className = 'btn-small';
    reset.textContent = '↺ Сбросить';
    reset.onclick = () => {
        clearColumns(section);
        for (const { box } of boxes) box.checked = true;
        applyColumnVisibility(table, section);
        updateSummary();
    };
    panel.appendChild(reset);

    details.appendChild(panel);
    return details;
}

/**
 * Собирает таблицу из ячеек.
 *
 * Строки выводятся через `textContent` (логины приходят от пользователей,
 * вставлять их как HTML нельзя). Ячейка-элемент DOM (например, кнопка)
 * добавляется как есть. Каждая ячейка получает `data-col` с заголовком: по
 * нему меню столбцов прячет колонку без перерисовки таблицы.
 */
function makeTable(headers, rows, emptyText, section) {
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
        th.dataset.col = header;
        headRow.appendChild(th);
    }

    const thead = document.createElement('thead');
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement('tbody');
    for (const row of rows) {
        const tr = document.createElement('tr');
        row.forEach((cell, index) => {
            const td = document.createElement('td');
            td.dataset.col = headers[index];
            if (cell instanceof Node) {
                td.appendChild(cell);
            } else {
                td.textContent = cell;
            }
            tr.appendChild(td);
        });
        tbody.appendChild(tr);
    }
    table.appendChild(tbody);

    applyColumnVisibility(table, section);
    return table;
}

/**
 * Рисует таблицу раздела вместе с меню столбцов.
 * `extra` — дополнительные элементы под таблицей (предупреждения).
 */
function mountTable(section, headers, rows, emptyText, extra = []) {
    const { wrap, columns } = TABLE_SECTIONS[section];
    const table = makeTable(headers, rows, emptyText, section);
    $(wrap).replaceChildren(table, ...extra);
    $(columns).replaceChildren(makeColumnsMenu(section, table, headers));
}

function renderServers(servers) {
    const rows = servers.map(server => [
        server.ip,
        `${server.active_services} / ${server.max_services}`,
        server.is_active ? '✅ активен' : '⏸ выключен',
        server.api_url || '—',
    ]);

    mountTable(
        'servers',
        ['IP', 'Услуги', 'Статус', 'Amnesia API'],
        rows,
        'Серверов пока нет',
    );
}

function formatDate(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
}

function renderUsers(users) {
    const rows = users.map(user => {
        const lifetime = user.role === 'lifetime';
        const roleBtn = document.createElement('button');
        roleBtn.className = 'btn-small';
        roleBtn.textContent = lifetime ? '⏹ Обычная' : '♾ Бессрочный';
        roleBtn.title = lifetime
            ? 'Снять бессрочность: услугам останется стандартный период подписки'
            : 'Сделать услуги пользователя бессрочными';
        roleBtn.onclick = () => setUserRole(user, roleBtn);

        return [
            String(user.id),
            user.username || '—',
            user.telegram_id ? String(user.telegram_id) : '—',
            user.is_admin ? '✅ админ' : '—',
            lifetime ? '♾ бессрочный' : 'обычная',
            `${user.services_active} / ${user.services_total}`,
            user.invite_code_used || '—',
            formatDate(user.created_at),
            roleBtn,
        ];
    });

    mountTable(
        'users',
        [
            'ID', 'Логин', 'Telegram', 'Админ', 'Роль',
            'Услуги (активн./всего)', 'Инвайт', 'Создан', 'Действие',
        ],
        rows,
        'Ничего не найдено',
    );
}

/**
 * Выдаёт или снимает роль «бессрочный».
 *
 * У бессрочного пользователя услуги не истекают и не удаляются; при возврате
 * обычной роли им остаётся стандартный период подписки от сегодняшнего дня.
 */
async function setUserRole(user, button) {
    const lifetime = user.role === 'lifetime';
    const who = user.username || `ID ${user.id}`;
    const confirmed = confirm(
        lifetime
            ? `Снять бессрочность с ${who}?\n\n` +
              'Услугам останется стандартный период подписки с сегодняшнего дня.'
            : `Сделать услуги пользователя ${who} бессрочными?`,
    );
    if (!confirmed) return;

    if (button) button.disabled = true;
    try {
        const result = await adminApi(`/admin/users/${user.id}/role`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ role: lifetime ? 'user' : 'lifetime' }),
        });
        if (result.warnings && result.warnings.length) {
            alert(
                'Роль изменена, но не всё удалось:\n\n' +
                result.warnings.join('\n'),
            );
        }
        await refreshAll();
    } catch (err) {
        handleApiError(err);
    } finally {
        if (button) button.disabled = false;
    }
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
    if (type === 'wireguard') return 'Компьютер';
    if (type === 'remnawave') return 'Мобильный';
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
            service.lifetime
                ? 'бессрочно'
                : (service.days_left > 0 ? `${service.days_left} дн.` : 'истекла'),
            service.server_ip || '—',
            deleteBtn,
        ];
    });

    mountTable(
        'services',
        ['ID', 'Владелец', 'Тип', 'Название', 'Осталось', 'Сервер', 'Действие'],
        rows,
        'Услуг не найдено',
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

// ========== Внешние подписки ==========

function renderExternal(services, warnings, users) {
    const hasUsers = users.length > 0;
    const optionsTemplate = document.createDocumentFragment();
    for (const user of users) {
        const option = document.createElement('option');
        option.value = String(user.id);
        option.textContent = userOptionLabel(user);
        optionsTemplate.appendChild(option);
    }

    const rows = services.map(item => {
        const select = document.createElement('select');
        select.className = 'external-user-select';

        const placeholder = document.createElement('option');
        placeholder.value = '';
        placeholder.textContent = hasUsers ? 'Выберите пользователя' : 'Нет пользователей';
        select.appendChild(placeholder);
        // Клон шаблона: у каждой строки свой список, менять его в одном месте нельзя
        select.appendChild(optionsTemplate.cloneNode(true));

        const linkBtn = document.createElement('button');
        linkBtn.className = 'btn-small';
        linkBtn.textContent = '🔗 Привязать';
        linkBtn.disabled = !hasUsers;
        linkBtn.onclick = () => linkExternal(item, select, linkBtn);

        const deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn-small btn-danger';
        deleteBtn.textContent = '🗑 Удалить';
        deleteBtn.onclick = () => deleteExternal(item, deleteBtn);

        const action = document.createElement('div');
        action.className = 'external-link-row';
        action.append(select, linkBtn, deleteBtn);

        return [
            serviceTypeLabel(item.service_type),
            item.name,
            item.server || '—',
            formatDate(item.expiration_date),
            item.is_active ? '✅ активна' : '⏸ выключена',
            item.details || '—',
            action,
        ];
    });

    const children = [];

    if (warnings && warnings.length) {
        const warn = document.createElement('p');
        warn.className = 'hint';
        warn.textContent = `⚠️ Не удалось проверить: ${warnings.join(', ')}`;
        children.push(warn);
    }

    mountTable(
        'external',
        ['Тип', 'Название', 'Сервер', 'Действует до', 'Статус', 'Детали', 'Действие'],
        rows,
        'Непривязанных подписок не найдено',
        children,
    );

    $('externalInfo').textContent = services.length
        ? `Найдено непривязанных: ${services.length}`
        : '';
}

function userOptionLabel(user) {
    const name = user.username || `ID ${user.id}`;
    return user.telegram_id ? `${name} · tg:${user.telegram_id}` : name;
}

async function loadExternal() {
    setBusy('loadExternalBtn', true);
    clearError('dashboardError');

    const params = new URLSearchParams();
    const type = $('externalType').value;
    if (type) params.set('service_type', type);

    try {
        // Список пользователей нужен для выпадающего списка в каждой строке
        const [options, data] = await Promise.all([
            adminApi('/admin/users/options'),
            adminApi(`/admin/external?${params.toString()}`),
        ]);
        externalLoaded = true;
        renderExternal(data.services, data.warnings, options.users);
    } catch (err) {
        handleApiError(err);
    } finally {
        setBusy('loadExternalBtn', false);
    }
}

async function linkExternal(item, select, button) {
    const userId = select.value;
    if (!userId) {
        select.focus();
        showError('dashboardError', 'Выберите пользователя из списка');
        return;
    }

    const owner = select.options[select.selectedIndex].textContent;
    const confirmed = confirm(
        `Привязать «${item.name}» к пользователю ${owner}?\n\n` +
        'Услуга появится в его кабинете и в боте.',
    );
    if (!confirmed) return;

    button.disabled = true;
    clearError('dashboardError');
    try {
        const service = await adminApi('/admin/external/link', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                service_type: item.service_type,
                external_id: item.external_id,
                name: item.name,
                server_ip: item.server,
                link: item.link,
                expiration_date: item.expiration_date,
                is_active: item.is_active,
                user_id: Number(userId),
            }),
        });

        // Привязанный ресурс ушёл из внешнего списка — обновляем оба раздела
        await loadServices();
        await loadExternal();
        const name = service.username || `ID ${service.user_id}`;
        $('externalInfo').textContent = `«${service.name}» привязана к ${name}`;
    } catch (err) {
        if (err.status === 403) {
            handleApiError(err);
        } else {
            showError('dashboardError', err.message);
        }
    } finally {
        button.disabled = false;
    }
}

async function deleteExternal(item, button) {
    const source = item.service_type === 'wireguard' ? 'Amnesia' : 'Remnawave';
    const confirmed = confirm(
        `Удалить «${item.name}» из ${source}?\n\n` +
        'Записи в базе у неё нет, откатить удаление нельзя.',
    );
    if (!confirmed) return;

    button.disabled = true;
    clearError('dashboardError');
    try {
        await adminApi('/admin/external/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                service_type: item.service_type,
                external_id: item.external_id,
                server_ip: item.server,
                protocol: item.protocol,
            }),
        });

        // Удалённый ресурс ушёл из внешнего списка — перезапрашиваем его
        await loadExternal();
        $('externalInfo').textContent = `«${item.name}» удалена`;
    } catch (err) {
        if (err.status === 403) {
            handleApiError(err);
        } else {
            showError('dashboardError', err.message);
        }
    } finally {
        button.disabled = false;
    }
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

// ========== Уведомления ==========

function truncate(text, limit) {
    return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

function renderNotices(notices) {
    const rows = notices.map(notice => [
        formatDate(notice.created_at),
        notice.title || '—',
        truncate(notice.message, 80),
        notice.telegram_total
            ? `${notice.telegram_sent} / ${notice.telegram_total}` +
              (notice.telegram_failed ? ` (не дошло ${notice.telegram_failed})` : '')
            : '—',
    ]);

    mountTable(
        'notices',
        ['Дата', 'Заголовок', 'Текст', 'Telegram'],
        rows,
        'Объявлений пока не было',
    );
}

async function loadNotices() {
    const data = await adminApi('/admin/notifications?limit=50');
    renderNotices(data.notifications);
}

async function sendNotice() {
    const result = $('noticeResult');
    const text = $('noticeText').value.trim();
    if (!text) {
        result.textContent = 'Введите текст уведомления';
        result.classList.remove('hidden');
        return;
    }

    clearError('dashboardError');
    result.textContent = '';
    result.classList.add('hidden');
    setBusy('sendNoticeBtn', true);

    try {
        const data = await adminApi('/admin/notifications', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                title: $('noticeTitle').value.trim() || null,
                message: text,
            }),
        });

        const notice = data.notification;
        if (!data.telegram_configured) {
            result.textContent = 'Бот не запущен — уведомление пока только в кабинетах';
        } else if (!notice.telegram_total) {
            result.textContent =
                'Нет пользователей с привязанным Telegram — только в кабинетах';
        } else {
            result.textContent =
                `Отправлено в Telegram: ${notice.telegram_sent} из ${notice.telegram_total}`;
        }
        result.classList.remove('hidden');

        $('noticeTitle').value = '';
        $('noticeText').value = '';
        await loadNotices();
    } catch (err) {
        if (err.status === 403) {
            handleApiError(err);
        } else {
            result.textContent = err.message;
            result.classList.remove('hidden');
        }
    } finally {
        setBusy('sendNoticeBtn', false);
    }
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
$('sendNoticeBtn').onclick = sendNotice;
$('loadExternalBtn').onclick = loadExternal;
$('externalType').onchange = () => {
    if (externalLoaded) loadExternal();
};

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
