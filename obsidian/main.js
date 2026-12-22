const {Plugin, ItemView, Notice}=require('obsidian');
const type='context-kit-map';
const files={map:'Context Map.html',workspace:'Workspace.html'};

class MapView extends ItemView{
  getViewType(){return type}
  getDisplayText(){return 'Context Kit'}
  getIcon(){return 'orbit'}
  async onOpen(){await this.show(this.screen||'map')}
  async show(screen,record=''){
    const adapter=this.app.vault.adapter;
    const file=files[screen];
    const version=(await adapter.stat(file))?.mtime;
    if(!version){new Notice('Rebuild this generated vault with Context Kit first.');return}
    const html=await adapter.read(file);
    const frame=document.createElement('iframe');
    frame.title=screen==='map'?'Context map':'Team workspace';
    frame.allowFullscreen=true;
    frame.style.cssText='display:block;width:100%;height:100%;border:0';
    frame.setAttribute('sandbox','allow-scripts allow-popups allow-popups-to-escape-sandbox');
    // Keep the iframe opaque. A route can only choose a bundled page and a record Key.
    frame.srcdoc=html.replace('<html lang="en">','<html lang="en" data-embedded="true" data-record="'+record+'">');
    this.contentEl.style.padding='0';
    this.contentEl.replaceChildren(frame);
    this.screen=screen;
    this.loaded=version;
    this.frame=frame;
  }
}

module.exports=class ContextKit extends Plugin{
  async onload(){
    this.registerView(type,leaf=>new MapView(leaf));
    const ws=this.app.workspace;
    const show=async screen=>{
      const leaf=ws.getLeavesOfType(type)[0]||ws.getLeaf('tab');
      await leaf.setViewState({type,active:true});
      await ws.revealLeaf(leaf);
      if(leaf.view instanceof MapView&&leaf.view.screen!==screen)await leaf.view.show(screen);
    };
    this.registerDomEvent(window,'message',event=>{
      const msg=event.data;
      if(event.origin!=='null'||msg?.type!=='context-kit-open'||!Object.hasOwn(files,msg.screen))return;
      if(typeof msg.record!=='string'||!/^[a-zA-Z0-9_-]{0,128}$/.test(msg.record))return;
      for(const {view} of ws.getLeavesOfType(type)){
        if(view instanceof MapView&&view.frame?.contentWindow===event.source)
          view.show(msg.screen,msg.record);
      }
    });
    this.registerInterval(window.setInterval(async()=>{
      for(const {view} of ws.getLeavesOfType(type)){
        if(!(view instanceof MapView)||!view.screen)continue;
        const changed=(await this.app.vault.adapter.stat(files[view.screen]))?.mtime;
        if(changed&&view.loaded!==changed)await view.show(view.screen);
      }
    },15000));
    this.addRibbonIcon('orbit','Open context map',()=>show('map'));
    this.addCommand({id:'open-sphere',name:'Open context map',callback:()=>show('map')});
    this.addCommand({id:'open-workspace',name:'Open team workspace',callback:()=>show('workspace')});
  }
};
