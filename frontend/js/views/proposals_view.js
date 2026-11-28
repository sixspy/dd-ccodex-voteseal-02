window.VSProposals = {
  data() {
    return {
      rows: [], err: "", detail: null,
      form: { code: "", council_id: 1, title: "", body: "", calldata_digest: "", note: "" },
      pub: { snapshot_id: 1, voting_secs: 3600 }
    };
  },
  async mounted(){ await this.load(); },
  methods: {
    async load(){ try{ this.rows = await VSApi.proposals(); this.err=""; } catch(e){ this.err=e.message; } },
    async create(){ try{ await VSApi.createProposal(this.form); await this.load(); } catch(e){ this.err=e.message; } },
    async open(id){ try{ this.detail = await VSApi.getProposal(id); } catch(e){ this.err=e.message; } },
    async publish(id){ try{ await VSApi.publishProposal(id, this.pub); await this.load(); await this.open(id); } catch(e){ this.err=e.message; } },
    async tally(id){ try{ await VSApi.tallyProposal(id); await this.load(); await this.open(id); } catch(e){ this.err=e.message; } },
    async cancel(id){ try{ await VSApi.cancelProposal(id); await this.load(); } catch(e){ this.err=e.message; } },
    statusClass(s){
      if (s === "passed" || s === "executed") return "ok";
      if (s === "failed" || s === "cancelled") return "bad";
      if (s === "voting" || s === "queued") return "warn";
      return "";
    },
  },
  template: `
  <div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="panel">
      <h2>起草提案</h2>
      <div class="form-row">
        <div class="field"><label>编号</label><input v-model="form.code" /></div>
        <div class="field"><label>议事会</label><input type="number" v-model.number="form.council_id" /></div>
        <div class="field"><label>标题</label><input v-model="form.title" /></div>
        <div class="field"><label>调用摘要</label><input v-model="form.calldata_digest" /></div>
      </div>
      <div class="field"><label>正文</label><textarea v-model="form.body"></textarea></div>
      <button class="btn" @click="create">保存草稿</button>
    </div>
    <div class="panel">
      <h2>提案列表</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>编号</th><th>标题</th><th>状态</th><th>赞成/反对/弃权</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.id">
              <td>{{ r.code }}</td><td>{{ r.title }}</td>
              <td><span class="tag" :class="statusClass(r.status)">{{ r.status }}</span></td>
              <td>{{ r.yes_power }} / {{ r.no_power }} / {{ r.abstain_power }}</td>
              <td>
                <button class="btn ghost" @click="open(r.id)">打开</button>
                <button class="btn ghost" v-if="r.status==='draft'" @click="publish(r.id)">公示投票</button>
                <button class="btn ghost" v-if="r.status==='voting'" @click="tally(r.id)">计票</button>
                <button class="btn ghost" v-if="['draft','voting'].includes(r.status)" @click="cancel(r.id)">取消</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="form-row" style="margin-top:0.75rem">
        <div class="field"><label>公示用快照 ID</label><input type="number" v-model.number="pub.snapshot_id" /></div>
        <div class="field"><label>投票秒数</label><input type="number" v-model.number="pub.voting_secs" /></div>
      </div>
    </div>
    <div class="panel" v-if="detail">
      <h2>提案详情 {{ detail.code }}</h2>
      <p>{{ detail.body }}</p>
      <p>调用摘要：{{ detail.calldata_digest }} · 快照 {{ detail.snapshot_id }}</p>
      <div v-if="detail.tally_records && detail.tally_records.length">
        <h3>计票台账（法定对与结果同票可联查）</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>结果</th><th>出席算力</th><th>法定线</th><th>通过线</th><th>法定</th><th>计票人</th></tr></thead>
            <tbody>
              <tr v-for="t in detail.tally_records" :key="t.id">
                <td><span class="tag" :class="t.result==='passed' ? 'ok' : (t.result==='failed' ? 'bad' : 'warn')">{{ t.result }}</span></td>
                <td>{{ t.cast_power }} / {{ t.total_power }}</td>
                <td>{{ t.quorum_bps }} bps</td>
                <td>{{ t.pass_bps }} bps</td>
                <td>{{ t.quorum_reached ? '已达' : '未达' }}</td>
                <td>{{ t.actor }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>`
};
