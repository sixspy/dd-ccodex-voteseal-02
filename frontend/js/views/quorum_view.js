window.VSQuorum = {
  data() {
    return {
      proposalId: 1,
      councilId: 1,
      preview: null,
      matrix: null,
      err: "",
    };
  },
  methods: {
    async loadPreview() {
      try {
        this.preview = await VSApi.quorumPreview(this.proposalId);
        this.err = "";
      } catch (e) {
        this.err = e.message;
      }
    },
    async loadMatrix() {
      try {
        this.matrix = await VSApi.quorumMatrix(this.councilId);
        this.err = "";
      } catch (e) {
        this.err = e.message;
      }
    },
  },
  async mounted() {
    await this.loadPreview();
    await this.loadMatrix();
  },
  template: `
  <div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="panel">
      <h2>单提案法定人数预估</h2>
      <div class="form-row">
        <div class="field"><label>提案 ID</label><input type="number" v-model.number="proposalId" /></div>
      </div>
      <button class="btn" @click="loadPreview">测算</button>
      <div v-if="preview" style="margin-top:0.75rem">
        <p>出席 bps {{ preview.turnout_bps }} · 赞成占比 bps {{ preview.yes_share_bps }}</p>
        <p>
          票面出席算力 <b>{{ preview.ballot_cast_power }}</b>
          · 法定线算力 <b>{{ preview.quorum_line_power }}</b>
          <span class="tag" :class="preview.reconciled ? 'ok' : 'bad'">{{ preview.reconciled ? '票面对账一致' : '票面对账不符' }}</span>
        </p>
        <p>
          法定人数
          <span class="tag" :class="preview.quorum_reached ? 'ok' : 'warn'">{{ preview.quorum_reached ? '已达' : '未达' }}</span>
          · 通过预估
          <span class="tag" :class="(preview.would_pass && preview.reconciled) ? 'ok' : 'bad'">{{ (preview.would_pass && preview.reconciled) ? '可通过' : '未通过' }}</span>
        </p>
        <p v-if="!preview.quorum_reached" class="msg err">出席不足法定人数：正式只能 failed，禁止 passed</p>
        <p>距法定人数缺口算力 {{ preview.gap_to_quorum }}</p>
      </div>
    </div>
    <div class="panel">
      <h2>议事会提案矩阵</h2>
      <div class="form-row">
        <div class="field"><label>议事会 ID</label><input type="number" v-model.number="councilId" /></div>
      </div>
      <button class="btn" @click="loadMatrix">刷新矩阵</button>
      <div class="table-wrap" v-if="matrix" style="margin-top:0.75rem">
        <table>
          <thead><tr><th>提案</th><th>状态</th><th>赞成</th><th>反对</th><th>弃权</th><th>票面出席</th><th>列面出席</th><th>对账</th><th>法定</th><th>通过</th></tr></thead>
          <tbody>
            <tr v-for="x in matrix.items" :key="x.proposal_id">
              <td>{{ x.code }}</td><td>{{ x.status }}</td>
              <td>{{ x.yes_power }}</td><td>{{ x.no_power }}</td><td>{{ x.abstain_power }}</td>
              <td>{{ x.ballot_cast_power }}</td><td>{{ x.column_cast_power }}</td>
              <td><span class="tag" :class="x.reconciled ? 'ok' : 'bad'">{{ x.reconciled ? '一致' : '不符' }}</span></td>
              <td>{{ x.quorum_reached ? '是' : '否' }}</td>
              <td>{{ (x.would_pass && x.reconciled) ? '是' : '否' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>`,
};
