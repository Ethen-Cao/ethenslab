const vs=require('vscode'), f=require('fs'), p=require('path'),assert=require('node:assert/strict');
exports.run = async function(){
 const result = {version:vs.version,engine:"vscode.markdown-language-features",count:0, images:0, local:0, errors:[],preview:false};
 try{
 const root=vs.workspace.workspaceFolders[0].uri.fsPath;
 await vs.extensions.getExtension(result.engine).activate();
 const uri=vs.Uri.file(p.join(root,'README.md'));
 const top=await vs.workspace.openTextDocument(uri);
 await vs.window.showTextDocument(top);
 await vs.commands.executeCommand('markdown.showPreviewToSide',uri);
 for(let i=0;i<40;i++){
   const tabs=vs.window.tabGroups.all.flatMap(g=>g.tabs);
   result.tabs=tabs.map(t=>[t.label,t.input?.viewType || 'source']);
   result.preview=tabs.some(t=>t.input instanceof vs.TabInputWebview||/markdown\.preview|markdown\.editor/i.test(t.input?.viewType||''));
   if(result.preview)break;
   await new Promise(done=>setTimeout(done,125));
 }
 const probe=await vs.commands.executeCommand('markdown.api.render',
   ['A / B', 'A  B','A ? B', '标点：，中文、内容（）！', '1. 二、状态与信号', 'A / B', 'ABC.abc', 'C# | 标题', 'AAOS · 音频', 'A+B', 'x&y', '中文—标题', 'A_B', 'X ~ Y', 'a `foo` b', 'x ↔ y','::: !', 'a   /   b'].map(x=>'## '+x).join('\n\n'));
 const allIds={};f.writeFileSync(p.join(__dirname,'../probe.html'),probe);
 const anchorChecks=[], ids=new Map();
 let docs=f.readdirSync(root,{recursive:true}).filter(s=>s.endsWith('.md')&&s!=='AGENTS.md'&&!s.startsWith('inbox/'));
 for(const name of docs){
   const src=p.join(root,name), body=f.readFileSync(src,'utf8');
   let html=await vs.commands.executeCommand('markdown.api.render',body);
   if (!html.includes('<h1'))result.errors.push([name,'no title']);
   result.count++;
   ids.set(src,new Set(Array.from(html.matchAll(/\bid="([^"]+)"/g),m=>decodeURIComponent(m[1]))));
   allIds[name]=[...html.matchAll(/<h[1-6] [^>]*?id="([^"]*)"/g)].map(m=>decodeURIComponent(m[1]));
   for (const hit of html.matchAll(/<a\b[^>]+href="([^"]*)#([^"]+)"/g)){
     if(!/^[a-z]+:|^\/\//i.test(hit[1]))anchorChecks.push([src,hit[1],hit[2]]);
   }
   for (const m of html.matchAll(/<(img|a)\b[^>]*?\b(?:src|href)="([^"]+)"/g)) {
     let addr=m[2].split(/[?#]/)[0];if(!addr||/^[a-z]+:|^\/\//i.test(addr))continue;
     if(m[1]==="img")result.images++;
     result.local++;
     let full=p.resolve(p.dirname(src),decodeURIComponent(addr.replaceAll('&amp;','&')));
     if(!full.startsWith(root+'/')||!f.existsSync(full))result.errors.push([name,addr]);
   }
 }
 f.writeFileSync(p.join(__dirname,'../headings.json'), JSON.stringify(allIds));
 result.anchors=anchorChecks.length;
 for(const [src,file,rawAnchor] of anchorChecks){
  const dst=file?p.resolve(p.dirname(src),decodeURIComponent(file)):src,anchor=decodeURIComponent(rawAnchor);
  if(!ids.get(dst)?.has(anchor)) result.errors.push([p.relative(root,src),rawAnchor, 'missing anchor', [...ids.get(dst)||[]].slice(0,4)]);
 }
 assert(result.count>=178);assert(result.images>=296);assert.equal(result.errors.length,0);
 }catch(e){result.errors.push(e.message);throw e}
 finally{f.writeFileSync(p.join(__dirname,'../result.json'),JSON.stringify(result,null,2))}
}
