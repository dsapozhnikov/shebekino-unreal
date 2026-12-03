// Usage: node export.cjs <v34 build/site> <output> [path to the v34 checkout's node_modules]
// Builds Three geometry and canvas artwork in headless Chromium without allocating a WebGL framebuffer.
const fs = require('node:fs/promises');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const { pipeline } = require('node:stream/promises');
const { createReadStream, createWriteStream } = require('node:fs');

async function main() {
  const [siteArg, outputArg, dependencies = path.join(process.cwd(), 'node_modules'), mode='scene'] = process.argv.slice(2);
  if (!siteArg || !outputArg) throw Error('Expected v34 build/site directory and export directory.');
  const { chromium } = require(require.resolve('playwright', { paths: [path.resolve(dependencies)] }));
  const site = path.resolve(siteArg), output = path.resolve(outputArg);
  const original = await fs.readFile(path.join(site, 'game.js'));
  const data = await fs.readFile(path.join(site, 'world-data.js'));
  const digest = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
  const digestText = bytes => digest(bytes.toString('utf8').replaceAll('\r\n','\n'));
  const releaseWorld = '3c8fc8535e06611d615268c764f58b2e318c952cdd61a94158ef09a4f5865e72';
  const versions = [
    {revision:'cc9f8d1', game:'38e3fd2a93bed1e29b80ca2244e923a211f8869c02848b8b1bc59480da03dea6', world:releaseWorld},
    {revision:'914e3cc', game:'b138bfd32d822208e21366c640752627d561441e17b5451c3d4e04a6780e372b', world:releaseWorld},
    {revision:'84e1a4e', game:'665587d8fa013e893db4aa8c049b565e7a9047b6766bd7e1c21c0cadedbbfde0',
      world:'301c8c452aca5d1f2a408d65ccac07bdd5ff0b18cf15a6a6a7a69c512a5f4980'}
  ];
  const gameHash = digestText(original), worldHash = digestText(data);
  const version = versions.find(v => v.game === gameHash && v.world === worldHash);
  if (!version) throw Error('Unsupported source pair: use v34, road revision 914e3cc, or Lenina revision 84e1a4e.');
  const {revision} = version;
  const marker = 'packs.clear();batches.clear();';
  const snapshot = 'const v34BakeRoots = scene.children.filter(obj => obj !== sky);';
  const renderer = 'new T.WebGLRenderer({canvas:view,antialias:!phoneMode,powerPreference:\'high-performance\'})';
  const cpu = '({domElement:view,shadowMap:{},capabilities:{getMaxAnisotropy:()=>1},setPixelRatio(){},setSize(){},setDrawingBufferSize(){}})';
  let game = original.toString().replace(marker, marker + snapshot).replace(renderer, cpu);
  if (!game.includes(snapshot) || !game.includes(cpu)) throw Error('Expected v34 batching and renderer markers.');
  // Display cases and hall mirrors are created after the player / NPC rigs.
  game = game.replace('const cafeReflections =', 'const v34BeforeGlass = scene.children.length;\nconst cafeReflections =')
    .replace('function renderCafeScene(camera)', 'v34BakeRoots.push(...scene.children.slice(v34BeforeGlass));\nfunction renderCafeScene(camera)');
  game += '\n' + await fs.readFile(path.join(__dirname,'read-scene.js'), 'utf8');
  if(mode==='grid') {
    const start=game.indexOf('function walkable(x,z){'),end=game.indexOf('let shadowX=',start);
    if(start<0||end<0)throw Error('Missing v34 walkability function.');
    const field=game.slice(start,end).replace('function walkable','function terrainWalkable')
      .replaceAll('!around(x,z).some(b=>insideFootprint(b,x,z,.29))','true')
      .replace('if(cafeDoorBlocks(x,z,.24)||marketGlassBlocks(x,z))return false;','');
    game+='\n'+field+'\n'+await fs.readFile(path.join(__dirname,'read-grid.js'),'utf8');
  }
  await fs.mkdir(path.join(output, 'textures'), {recursive:true});
  const writeKey = crypto.randomUUID();
  const mime = {'.png':'image/png','.jpg':'image/jpeg','.js':'text/javascript','.css':'text/css','.html':'text/html','.wav':'audio/wav'};
  const server = http.createServer(async (req,res) => {
    try {
      const target = new URL(req.url, 'http://localhost').pathname;
      if (req.method === 'POST' && target.startsWith('/' + writeKey + '/')) {
        const name = target.slice(writeKey.length + 2);
        if (!/^(scene\.bin|scene\.json|navigation\.json|navigation-grid\.(json|bin)|textures\/\d+\.png)$/.test(name)) {
          res.writeHead(400).end(); return;
        }
        const destination=path.join(output,name);
        await pipeline(req, createWriteStream(destination+'.tmp'));
        await fs.rename(destination+'.tmp',destination);
        res.writeHead(204).end(); return;
      }
      if (req.method !== 'GET' || !/^\/(index\.html|game\.css|game\.js|world-data\.js|three\.min\.js|assets\/[\w.-]+)$/.test(target)) {
        res.writeHead(404).end(); return;
      }
      if (target === '/game.js') {res.writeHead(200, {'Content-Type':'text/javascript; charset=utf-8'}).end(game); return;}
      const filename = path.join(site, target.slice(1));
      const stat = await fs.stat(filename);
      res.writeHead(200, {'Content-Type':mime[path.extname(filename)],'Content-Length':stat.size});
      await pipeline(createReadStream(filename), res);
    } catch (error) {
      if (!res.headersSent) res.writeHead(500);
      res.end();
    }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await chromium.launch({channel:'chrome',headless:true,args:['--js-flags=--max-old-space-size=6144']});
    const page = await browser.newPage({viewport:{width:1200,height:700}});
    page.on('console',msg=>{if(msg.text().startsWith('[v34]'))console.log(msg.text());});
    page.on('pageerror',err=>console.error(err.message));
    await page.addInitScript(()=>{window.requestAnimationFrame = () => 0;});
    const response = await page.goto('http://127.0.0.1:' + server.address().port + '/index.html', {timeout:300000,waitUntil:'load'});
    if (!response.ok()) throw Error('Could not load v34.');
    await page.waitForFunction(()=>typeof window.exportV34Scene==='function',null,{timeout:10000});
    let result;
    if(mode==='grid'){
      const scene=JSON.parse(await fs.readFile(path.join(output,'scene.json'),'utf8'));
      const nav=JSON.parse(await fs.readFile(path.join(output,'navigation.json'),'utf8'));
      const tiles=require('./grid-tiles.cjs')(scene,await fs.readFile(path.join(output,'scene.bin')),nav);
      result=await page.evaluate(({key,tiles})=>window.exportV34Grid(key,tiles),{key:writeKey,tiles});
    }else result=await page.evaluate(({key,mode,revision})=>window.exportV34Scene(key,mode,revision),{key:writeKey,mode,revision});
    console.log(JSON.stringify(result));
  } finally {if (browser) await browser.close(); server.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
