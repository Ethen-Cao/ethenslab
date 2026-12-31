/** Resolve one Web environment for both Node dependencies and the browser bundle. */
import {statSync} from 'node:fs';
import {createRequire} from 'node:module';
import {join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const fallback = fileURLToPath(new URL('../.local', import.meta.url));
const home = process.env.HARDWARE_3D_HOME;
const roots = home ? [resolve(home), fallback] : [fallback];
const candidates = roots.flatMap(root => [join(root, 'env/web'), join(root, 'web')]);
const web = candidates.find(path =>
  statSync(join(path, 'node_modules'), {throwIfNoEntry: false})?.isDirectory()
) ?? candidates[0];

export const webModules = join(web, 'node_modules');
export const local = createRequire(join(web, 'package.json'));
