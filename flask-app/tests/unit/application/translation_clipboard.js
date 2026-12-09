const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const mode = process.argv[3];
const prompt = 'Prompt: "žluťoučký" & <record>\nNext line';
const handlers = new Map();
const hidden = new Map();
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
    navigator
});
(async () => {
    const click = handlers.get('#copy-translation-prompt:click');
    assert.ok(click);
    await click();
    assert.equal(copied, mode === 'success' ? prompt : undefined);
    assert.equal(hidden.get('#translation-prompt-copied'), mode !== 'success');
    assert.equal(hidden.get('#translation-prompt-copy-failed'), mode === 'success');
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
