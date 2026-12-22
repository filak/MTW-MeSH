const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const mode = process.argv[3];
const prompt = 'Prompt: "žluťoučký" & <record>\nNext line';
const handlers = new Map();
const hidden = new Map();
const frames = new Map();
let frameId = 0;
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
        },
        requestAnimationFrame(callback) {
            frames.set(++frameId, callback);
            return frameId;
        },
        cancelAnimationFrame(id) {
            frames.delete(id);
        }
    }
});

function paintFrame() {
    assert.equal(frames.size, 1);
    const callbacks = [...frames.values()];
    frames.clear();
    callbacks.forEach(callback => callback());
}

function showPendingAlert() {
    paintFrame();
    assert.equal(hidden.get('#translation-prompt-copied'), true);
    paintFrame();
    assert.equal(frames.size, 0);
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
        dismiss();
        assert.equal(frames.size, 0);
        await click();
        paintFrame();
        dismiss();
        assert.equal(frames.size, 0);
        assert.equal(hidden.get('#translation-prompt-copied'), true);
        await click();
        showPendingAlert();
        assert.equal(hidden.get('#translation-prompt-copied'), false);
    }
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
