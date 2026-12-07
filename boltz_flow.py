"""Use the provided frozen SmolVLA + Boltzmann prior with a verified Metis sampler."""
import fcntl
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'tools'))
from metis_cloud import bind_source, integer_couplings, save_receipt, validate_spins

EXPECTED_SOURCE = '21530b27acfaaabfc24ffbc6dccc682dda56cbe5819f28dea3a48fdb2df00a20'


def correct_reference_bias(hh, bias):
    # The provided builder returns W_hh/8 and b_eff/4 + sum(W_hh)/4.
    # For E(x)=-b_eff*x-x'W_hh*x/2 with x=(1+s*r)/2, the off-diagonal
    # reference column in -s'As is b_eff/4 + sum(W_hh)/8.
    return hh, bias - hh.sum(axis=0)


class MetisSampler:
    def __init__(self, initial_temperature, alpha, cutoff_temperature, iterations_per_t,
                 size_limit, process_num, rand_seed):
        from metis_sdk import Optimizer
        self.opt = Optimizer(api_key=os.environ['METIS_API_KEY'])
        self.backend = os.environ['SMOLVLA_SOLVER']
        if self.backend not in ('sa','cim'):
            raise ValueError(self.backend)
        self.folder = Path(os.environ['METIS_RECEIPTS'])
        self.params = dict(initial_temperature=initial_temperature, alpha=alpha, cutoff_temperature=cutoff_temperature,
                           iterations_per_t=iterations_per_t,num_reads=max(20,size_limit),rand_seed=rand_seed)
        self.required_candidates = 1
        self.limit = size_limit
        self.trial = 'train'
        self.sequence = 0
        self.completed_receipts = []

    def reserve_fast_samples(self,key,count):
        limit=os.environ.get('HALL_CIM_FAST_BUDGET')
        if limit is None:
            return
        self.folder.mkdir(parents=True,exist_ok=True)
        path=self.folder/'cim_fast_budget.json'
        with (self.folder/'cim_fast_budget.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            entries=json.loads(path.read_text()) if path.exists() else {}
            if key not in entries:
                if sum(entries.values())+count>int(limit):
                    raise RuntimeError('The requested CIM Fast sampling budget is exhausted')
                entries[key]=count
                temp=path.with_suffix('.tmp')
                temp.write_text(json.dumps(entries,indent=2))
                temp.replace(path)

    def solve(self, matrix):
        from metis_sdk import Ising, SAParameters
        j, scale, bound, shift = integer_couplings(matrix)
        problem = Ising(J=j,h=np.zeros(len(j),dtype=np.int32))
        self.sequence += 1
        params = self.params if self.backend == 'sa' else dict(sample_number=max(10,self.required_candidates))
        prefix = json.dumps(['hall-urdf-v2',self.trial,self.sequence,self.backend,params],sort_keys=True).encode()
        key = hashlib.sha256(prefix + np.asarray(matrix,dtype='<f8').tobytes()).hexdigest()
        qhash = hashlib.sha256(j.astype('<i4').tobytes()).hexdigest()
        path = self.folder/(key+'.json')
        matrix_folder = self.folder/'matrices'
        matrix_folder.mkdir(parents=True,exist_ok=True)
        matrix_path = matrix_folder/(qhash+'.npz')
        if not matrix_path.exists():
            temp = matrix_path.with_suffix('.partial')
            with temp.open('wb') as output:
                np.savez_compressed(output,J=j.astype('<i2'))
            temp.replace(matrix_path)
        saved = json.loads(path.read_text()) if path.exists() else {}
        if saved.get('status') == 'completed':
            if saved['matrix_sha256'] != qhash or not saved['task_id']:
                raise ValueError('Receipt does not match Ising input')
            spins = [validate_spins(j,c['values'],c['energy']) for c in saved['candidates']]
        else:
            record = dict(backend='metis.cloud.'+self.backend, trial=self.trial, sequence=self.sequence,
                          matrix_sha256=qhash,idempotency_key=key, scale=scale,
                          float_quantization_bound=bound,kaiwu_constant=shift,requested_parameters=params)
            if self.backend == 'cim':
                self.reserve_fast_samples(key,params['sample_number'])
            if self.backend == 'sa':
                task = self.opt.submit_task(problem,optimizer='sa',parameters=SAParameters(**params),idempotency_key=key)
                save_receipt(self.folder,key,dict(record,task_id=task,status='submitted'))
                result = self.opt.wait_task(task,timeout=600)
                if result.task_id != task:
                    raise ValueError('SA result belongs to another job')
            else:
                if 'sample_number' in inspect.signature(self.opt.submit_task).parameters:
                    task = self.opt.submit_task(problem,optimizer='cim',sample_number=params['sample_number'],idempotency_key=key)
                    save_receipt(self.folder,key,dict(record,task_id=task,status='submitted'))
                    result = self.opt.wait_task(task,timeout=600)
                    if result.task_id != task:
                        raise ValueError('CIM result belongs to another job')
                else:
                    if saved.get('task_id'):
                        result = self.opt.wait_task(saved['task_id'],timeout=600)
                    else:
                        method = self.opt.cim
                        options = dict(sample_number=max(10,self.required_candidates))
                        if 'idempotency_key' in inspect.signature(method).parameters:
                            options['idempotency_key'] = key
                        elif saved.get('status') == 'submitting':
                            raise RuntimeError('Unresolved CIM submission. Recover its task_id from Metis before retrying.')
                        save_receipt(self.folder,key,dict(record,status='submitting'))
                        try:
                            result = method(problem,**options)
                        except Exception as error:
                            if getattr(error,'task_id',None):
                                save_receipt(self.folder,key,dict(record,task_id=error.task_id,status='submitted'))
                            raise
            if not result.task_id:
                raise ValueError('Metis returned no job ID')
            best = validate_spins(j,result.values,result.energy)
            spins = [best]
            energies = [int(result.energy)]
            removed_best = False
            for candidate in result.candidates or []:
                x,e = ((candidate['values'],candidate['energy']) if isinstance(candidate,dict)
                       else (candidate.values,candidate.energy))
                x = validate_spins(j,x,e)
                if not removed_best and np.array_equal(x,best):
                    removed_best = True
                    continue
                spins.append(x)
                energies.append(int(e))
            record.update(status='completed',task_id=result.task_id,effective_parameters=result.effective_parameters,
                          candidates=[dict(energy=e,values=x.tolist()) for x,e in zip(spins,energies)])
            save_receipt(self.folder,key,record)
        if min(len(spins),self.limit) < self.required_candidates:
            raise ValueError('Cloud backend returned too few candidates for the real EBM')
        self.completed_receipts.append(key)
        return np.stack(spins[:self.limit])


def bind_verified_source():
    source = HERE.parent/'assets/SmolVLA_EBM_SA_CIM_sources/smolvla_ebm/modeling_smolvla_ebm.py'
    if hashlib.sha256(source.read_bytes()).hexdigest() != EXPECTED_SOURCE:
        raise ValueError('Recheck the reference-field conversion for the new EBM source revision')
    module = bind_source()
    cls = module.SmolVLAEBM
    if not getattr(cls,'_hall_corrected_reference_field',False):
        upstream = cls._build_hidden_problem_cpu
        def build(self, visible, bm):
            return correct_reference_bias(*upstream(self,visible,bm))
        cls._build_hidden_problem_cpu = build
        cls._hall_corrected_reference_field = True
    module.SimulatedAnnealingOptimizer = MetisSampler
    return module
