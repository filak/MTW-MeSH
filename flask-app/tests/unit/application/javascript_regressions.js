// This small jQuery double checks handler behavior, not browser rendering.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const elements = new Map();
const handlers = new Map();

function element(tag, attrs = {}) {
    return {
        tag,
        attrs,
        value: attrs.value ?? '',
        text: '',
        children: [],
        visible: true
    };
}
for (const [id, data] of Object.entries(input.elements)) {
    elements.set(id, element(data.tag, data.attrs));
}
for (const [id, data] of Object.entries(input.elements)) {
    if (data.parent) elements.get(data.parent).children.push(elements.get(id));
}
const document = {};
const rejectedEntry = element('a', {
    'data-apid': 'rejected-audit'
});
rejectedEntry.data = {
    apid: 'rejected-audit',
    tstate: 'rejected',
    'terms-old': 'Previous term',
    'terms-new': 'Proposed term'
};
elements.get('updateAuditForm').data = {
    descpage: '/search/'
};
let expanded = false;
let opened = false;

class Selection {
    constructor(items) {
        this.items = items;
        this.length = items.length;
        items.forEach((item, index) => {
            this[index] = item;
        });
    }
    ready(callback) {
        callback();
        return this;
    }
    tooltip() {
        return this;
    }
    draggable() {
        return this;
    }
    on(name, callback) {
        for (const item of this.items) handlers.set(`${item.attrs.id}:${name}`, callback);
        return this;
    }
    click(callback) {
        return this.on('click', callback);
    }
    change(callback) {
        return callback ? this.on('change', callback) : this;
    }
    find(selector) {
        return $(selector);
    }
    data(name) {
        return this.items[0]?.data?.[name];
    }
    text(value) {
        if (value === undefined) return this.items[0]?.text;
        for (const item of this.items) {
            item.text = String(value);
            item.children = [];
        }
        return this;
    }
    val(value) {
        if (value === undefined) return this.items[0]?.value;
        for (const item of this.items) item.value = value;
        return this;
    }
    attr(name, value) {
        if (value === undefined) return this.items[0]?.attrs[name];
        for (const item of this.items) item.attrs[name] = value;
        return this;
    }
    prop(name, value) {
        for (const item of this.items) item[name] = value;
        return this;
    }
    removeAttr(name) {
        for (const item of this.items) delete item.attrs[name];
        return this;
    }
    empty() {
        return this.text('');
    }
    append(...children) {
        for (const item of this.items) {
            for (const child of children) item.children.push(...$(child).items);
        }
        return this;
    }
    html(value) {
        assert.equal(value, '', 'Record values must not be interpreted as HTML');
        return this.empty();
    }
    show() {
        for (const item of this.items) item.visible = true;
        return this;
    }
    hide() {
        for (const item of this.items) item.visible = false;
        return this;
    }
    filter(callback) {
        return new Selection(this.items.filter(item => callback.call(item)));
    }
    first() {
        return new Selection(this.items.slice(0, 1));
    }
    closest(selector) {
        assert.equal(selector, '.collapse');
        return this;
    }
    collapse(action) {
        assert.equal(action, 'show');
        expanded = this.length > 0;
        return this;
    }
    trigger(name) {
        assert.equal(name, 'click');
        if (this.length) {
            opened = true;
            show('showHistoryModal', this.items[0].data);
        }
        return this;
    }
}

function $(selector) {
    if (selector instanceof Selection) return selector;
    if (selector === document) return new Selection([]);
    if (typeof selector === 'string') {
        if (selector === '#accordionHistory a[data-apid]') {
            return new Selection([rejectedEntry]);
        }
        if (selector.startsWith('<')) {
            const tag = selector.match(/^<(\w+)/)[1];
            return new Selection([element(tag)]);
        }
        if (selector.startsWith('#')) {
            const item = elements.get(selector.slice(1));
            return new Selection(item ? [item] : []);
        }
        return new Selection([]);
    }
    return new Selection(selector ? [selector] : []);
}

vm.runInNewContext(fs.readFileSync(input.script, 'utf8'), {
    $,
    document,
    URLSearchParams,
    window: {
        location: {
            search: input.scenario === 'rejection' ?
                '?tab=history&apid=rejected-audit' : input.scenario === 'missing-rejection' ?
                '?tab=history&apid=missing' : ''
        }
    }
});

function show(id, data) {
    const target = elements.get(id);
    const callback = handlers.get(`${id}:show.bs.modal`);
    assert.ok(callback, `Missing modal handler: ${id}`);
    callback.call(target, {
        currentTarget: target,
        relatedTarget: {
            data
        }
    });
}

function content(item) {
    assert.ok(item, 'Expected a rendered template element');
    return item.text + item.children.map(content).join('');
}

const literal = '<img src=x onerror=alert(1)> & "žluťoučký"';
const audit = {
    label: literal,
    event: 'update_note',
    dui: 'D000001',
    cui: 'M000001',
    backlink: 's',
    tstate: 'approved',
    rstate: 'success',
    resolvedby: literal,
    updated: '2026-12-08',
    note: 'Previous comment',
    apid: '7',
    params: literal,
    'terms-old': literal,
    'terms-new': literal,
    'scn-old': literal,
    'scn-new': literal
};
elements.get('updateAuditForm').data = {
    descpage: '/search/'
};

if (input.scenario === 'rejection') {
    assert.equal(expanded, true);
    assert.equal(opened, false, 'The review modal must stay closed after rejection');
} else if (input.scenario === 'missing-rejection') {
    assert.equal(expanded, false);
    assert.equal(opened, false);
} else if (input.scenario === 'audit') {
    show('showHistoryModal', audit);
    for (const id of ['historyParams', 'historyTermsOld', 'historyTermsNew', 'historyScnOld', 'historyScnNew']) {
        assert.equal(content(elements.get(id)), literal, id);
    }
    assert.ok(content(elements.get('historyDetailTitle')).includes(literal));
    assert.equal(elements.get('noteAudit').value, 'Previous comment');
    show('showHistoryModal', {
        ...audit,
        tstate: 'pending',
        note: 'None',
        params: '',
        'terms-old': ''
    });
    assert.equal(elements.get('noteAudit').value, '');
    assert.equal(content(elements.get('historyParams')), '');
    assert.equal(content(elements.get('historyTermsOld')), '');
    assert.equal(elements.get('auditApproveButt').visible, true);
} else if (input.scenario === 'viewer') {
    show('showHistoryModal', audit);
    assert.equal(content(elements.get('noteAuditLabel')), 'Previous comment');
    show('showHistoryModal', {
        ...audit,
        tstate: 'pending',
        note: 'None'
    });
    assert.equal(content(elements.get('noteAuditLabel')), '');
} else if (input.scenario === 'notes') {
    elements.get('noteTrx').value = 'Unsaved text';
    show('editNote', {
        predicate: 'annotation',
        note: literal,
        tnote: literal,
        label: literal
    });
    assert.equal(elements.get('noteTrx').value, literal);
    const changed = handlers.get('noteTrx:input');
    assert.ok(changed, 'Text changes must be tracked without waiting for blur');
    changed.call(elements.get('noteTrx'));
    assert.equal(elements.get('noteTrxChanged').value, 'true');
    show('editNote', {
        predicate: 'annotation',
        note: '',
        tnote: '',
        label: ''
    });
    assert.equal(elements.get('noteTrx').value, '');
    assert.equal(elements.get('noteTrxChanged').value, 'false');
} else if (input.scenario === 'scope') {
    show('editScopeNote', {
        label: literal,
        cpid: 'F123',
        concept: 'id',
        active: false,
        enable: 'scn',
        scne: literal,
        scnt: literal,
        'source-note': literal
    });
    assert.ok(content(elements.get('scopeNoteLabel')).includes(literal));
    assert.equal(elements.get('scopeNoteTrx').value, literal);
    assert.equal(elements.get('scopeNoteEng').value, literal);
    assert.equal(elements.get('scopeNoteTrx').disabled, true);
    assert.equal(elements.get('sourceNote').value, literal);
    assert.equal(elements.get('sourceNoteOriginal').value, literal);
    assert.equal(elements.get('sourceNote').disabled, true);
    handlers.get('sourceNote:input').call(elements.get('sourceNote'));
    assert.equal(elements.get('sourceNoteChanged').value, 'true');
    show('editScopeNote', {
        label: '',
        cpid: '',
        concept: '',
        active: true,
        scn: 'Default',
        scnt: ''
    });
    assert.equal(elements.get('scopeNoteTrx').value, '');
    assert.equal(elements.get('scopeNoteEng').value, '');
    assert.equal(elements.get('scopeNoteDefault').value, 'Default');
    assert.equal(elements.get('scopeNoteEngGroup').visible, false);
    assert.equal(elements.get('scopeNoteTrx').disabled, false);
    assert.equal(elements.get('sourceNote').value, '');
    assert.equal(elements.get('sourceNoteOriginal').value, '');
    assert.equal(elements.get('sourceNoteChanged').value, 'false');
    assert.equal(elements.get('sourceNote').disabled, false);
    show('editScopeNote', {
        label: '',
        cpid: '',
        concept: '',
        active: true,
        enable: 'scn',
        scne: 'New',
        scnt: ''
    });
    assert.equal(elements.get('scopeNoteDefault').value, '');
    assert.equal(elements.get('scopeNoteEngGroup').visible, true);
}
