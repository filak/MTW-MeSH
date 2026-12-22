const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const mode = process.argv[3];
const prompt = 'Prompt: "žluťoučký" & <record>\nNext line';
const handlers = new Map();
const hidden = new Map();
const timers = new Map();
let timerId = 0;
let copied;

function $(selector) {
    const selection = new Proxy({}, {
        get(target, name) {
            if (name === 'ready') return callback => callback();
            if (name === 'on') return (event, callback) => handlers.set(`${selector}:${event}`, callback);
            if (name === 'text') return () => JSON.stringify(prompt);
            if (name === 'prop') return (property, value) => {
                assert.equal(property, 'hidden');
                hidden.set(selector, value);
            };
            return () => selection;
        }
    });
    return selection;
}
const navigator = mode === 'unavailable' ? {} : {
    clipboard: {
        async writeText(text) {
            if (mode === 'denied') throw new Error('Permission denied');
            copied = text;
        }
    }
};
vm.runInNewContext(fs.readFileSync(process.argv[2], 'utf8'), {
    $,
    document: {},
    URLSearchParams,
    window: {
        navigator,
        location: {
            search: ''
        }
    },
    setTimeout(callback, delay) {
        assert.equal(delay, 150);
        timers.set(++timerId, callback);
        return timerId;
    },
    clearTimeout(id) {
        timers.delete(id);
    }
});

function showPendingAlert() {
    assert.equal(timers.size, 1);
    const callbacks = [...timers.values()];
    timers.clear();
    callbacks.forEach(callback => callback());
}
(async () => {
    const click = handlers.get('#copy-translation-prompt:click');
    assert.ok(click);
    await click();
    assert.equal(hidden.get('#translation-prompt-copied'), true);
    if (mode === 'success') showPendingAlert();
    assert.equal(copied, mode === 'success' ? prompt : undefined);
    assert.equal(hidden.get('#translation-prompt-copied'), mode !== 'success');
    assert.equal(hidden.get('#translation-prompt-copy-failed'), mode === 'success');
    if (mode === 'success') {
        await click();
        assert.equal(hidden.get('#translation-prompt-copied'), true);
        await click();
        assert.equal(hidden.get('#translation-prompt-copied'), true);
        showPendingAlert();
        assert.equal(hidden.get('#translation-prompt-copied'), false);
        const dismiss = handlers.get('#dismiss-translation-prompt-copied:click');
        assert.ok(dismiss);
        dismiss();
        assert.equal(hidden.get('#translation-prompt-copied'), true);
        await click();
        showPendingAlert();
        assert.equal(hidden.get('#translation-prompt-copied'), false);
    }
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
