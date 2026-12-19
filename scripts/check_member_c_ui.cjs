// Start scripts.demo_member_c first. NODE_PATH must include playwright.
const { chromium } = require('playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
async function main() {
    const out = path.resolve(process.argv[2] || 'test_reports/member-c-browser');
    await fs.mkdir(out, { recursive: true });
    const browser = await chromium.launch({ headless: true,
        ...(process.env.MEMBER_C_BROWSER_CHANNEL ? { channel: process.env.MEMBER_C_BROWSER_CHANNEL } : {}) });
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    try {
        // No external CDN should be needed for human decisions.
        await page.route('**/*', route => {
            const url = new URL(route.request().url());
            return url.hostname === '127.0.0.1' || url.protocol === 'data:' ? route.continue() : route.abort();
        });
        await page.goto('http://127.0.0.1:5056/');
        await page.locator('#instructionInput').fill('Mock：准备并发送会议通知');
        await page.locator('#btnRun').click();
        await page.locator('#humanDialog[open]').waitFor();
        await page.getByRole('button', { name: '项目小组', exact: true }).click();
        await page.locator('#humanSubmit').click();
        await page.locator('#humanResume').waitFor();
        await page.screenshot({ path: path.join(out, 'takeover.png') });
        await page.locator('#humanResume').click();
        await page.locator('#humanAllow').waitFor();
        await page.waitForFunction(() => document.getElementById('humanScreenshot').width === 400);
        if (await page.evaluate(() => document.activeElement.id) !== 'humanReject') {
            throw new Error('Reject must receive initial keyboard focus');
        }
        await page.screenshot({ path: path.join(out, 'confirmation.png') });
        await page.locator('#humanAllow').click();
        await page.waitForFunction(() => currentState === 'finished');
        if (await page.locator('#humanDialog').evaluate(el => el.open)) throw new Error('Stale dialog remained open');
        await page.screenshot({ path: path.join(out, 'completed.png') });
        if (errors.length) throw new Error(errors.join('\n'));
        await fs.writeFile(path.join(out, 'result.json'), JSON.stringify({
            result: 'passed', level: 'browser + mock device/model',
            checks: ['offline UI assets', 'question option', 'takeover resume',
                'confirmation screenshot', 'reject focus', 'explicit approval', 'completion', 'no JS errors'],
        }, null, 2));
        console.log('Browser + Mock checks passed');
    } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
