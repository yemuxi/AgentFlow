// Run against an isolated demo.py --offline instance.
import { chromium, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
const url=process.env.DEMO_URL||'http://127.0.0.1:5184'
const dir=process.env.SHOTS||'../.agentflow/screens'
await mkdir(dir,{recursive:true})
const browser=await chromium.launch()
try{
const page=await browser.newPage({viewport:{width:1440,height:920}})
const errors=[]
page.on('pageerror',e=>errors.push(e.message))
page.on('console',m=>{if(m.type()==='error')errors.push(m.text().slice(0,120))})
const button=name=>page.getByRole('button',{name,exact:true}).first()
const shot=name=>page.screenshot({path:dir+'/'+name+'.png'})
const wait=async type=>expect.poll(async()=>{
 const {runs}=await (await page.request.get(url+'/api/traces')).json()
 return runs.find(r=>r.task_type===type&&!before.has(r.run_id))?.status
},{timeout:60000}).toBe('completed')
const before=new Set((await (await page.request.get(url+'/api/traces')).json()).runs.map(r=>r.run_id))
try{
await page.goto(url)
await button('Deep analysis').click()
await expect(page.locator('textarea')).toHaveValue('/deep yemuxi/AgentFlow')
await page.locator('textarea').press('Enter')
await wait('repository')
await expect(page.locator('a[href*="/blob/"]').first()).toBeVisible({timeout:10000})
await page.getByRole('heading',{name:'Source',exact:true}).last().evaluate(el=>el.scrollIntoView({block:'center'}))
await page.evaluate(()=>document.fonts.ready)
await shot('workspace')
await button('Knowledge base').click()
await page.getByPlaceholder('Collection name').fill('Engineering notes')
await button('Create').click()
await page.locator('.workbench input[type=file]').setInputFiles({name:'guide.md',mimeType:'text/markdown',buffer:Buffer.from('# Storage\nSQLite stores graph checkpoints.\n# Events\nRedis carries commands.')})
await expect(page.getByText(/Indexed documents · 1$/)).toBeVisible()
await page.getByPlaceholder('Search documents and source code').fill('SQLite')
await button('Preview').click()
await expect(page.locator('article pre').first()).toContainText('SQLite')
await shot('knowledge')
await button('Ask in chat').click()
await wait('knowledge')
await button('Run monitor').click()
await expect(page.getByText(/Trace · /).first()).toBeVisible()
await page.getByLabel('task_type',{exact:true}).selectOption('repository')
await page.locator('.workbench details summary').first().click()
await expect(page.locator('.workbench details[open] pre')).toContainText('span_id')
const [download]=await Promise.all([page.waitForEvent('download'),button('CSV').click()])
expect(download.suggestedFilename()).toBe('runs.csv')
await shot('monitor')
await page.setViewportSize({width:390,height:844})
await shot('mobile')
expect(await page.locator('.workbench').evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true)
await button('Back to chat').click()
await page.getByTitle('Toggle sessions sidebar').click()
await button('Knowledge base').click()
await expect(page.getByText(/Engineering notes/).first()).toBeVisible()
expect(errors).toEqual([])
console.log('Workspace, source citation, file indexing, chat, trace, CSV and mobile navigation passed.')
}catch(e){await shot('error');console.log(errors);throw e}
}finally{await browser.close()}
