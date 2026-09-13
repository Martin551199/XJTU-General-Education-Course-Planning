const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const root=path.join(__dirname,'../dist/client'),data=JSON.parse(fs.readFileSync(path.join(root,'data/catalog.json'),'utf8'));
test('browser bundle excludes account state and source captures',()=>{
  for(const c of data.courses){assert.ok(!Object.hasOwn(c,'selected'));assert.ok(!Object.hasOwn(c,'siteConflict'));}
  for(const name of ['data/profile.json','data/raw-pages.json','server.py','方案导出','资料/西交选修课民间推荐表.xlsx'])assert.ok(!fs.existsSync(path.join(root,name)));
  const app=fs.readFileSync(path.join(root,'app.js'),'utf8');
  assert.ok(!app.includes('fetch('));assert.ok(app.includes('retained:[]'));assert.ok(app.includes("URL.createObjectURL(blob)"));
  assert.ok(app.includes('xjtu-general-planner-public-v1'));
  const cloud=fs.readFileSync(path.join(root,'sync-ui-cloud.js'),'utf8');
  assert.ok(cloud.includes('/api/sync/latest'));assert.ok(!cloud.includes('SYNC_UPLOAD_SECRET'));
});
test('public HTML local assets and source links resolve',()=>{
  const html=fs.readFileSync(path.join(root,'planner.html'),'utf8');
  for(const m of html.matchAll(/(?:src|href)="([^"#][^"]*)"/g)){if(/^(https?:|data:)/.test(m[1]))continue;assert.ok(fs.existsSync(path.join(root,m[1].split('?')[0])),m[1]);}
});
